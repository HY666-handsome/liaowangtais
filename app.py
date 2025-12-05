#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import json
import os
import random
import re
import threading
import datetime
import sqlite3
import logging
from logging.handlers import RotatingFileHandler
import requests
from flask import Flask, render_template, request, jsonify, session, redirect, url_for
from flask_socketio import SocketIO, join_room, leave_room, emit
import emoji
from openai import OpenAI
from werkzeug.security import generate_password_hash, check_password_hash

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        RotatingFileHandler('chat_server.log', maxBytes=10*1024*1024, backupCount=5),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger('chat_server')

# 读取配置文件
CONFIG_FILE = 'config.json'

# 默认配置
DEFAULT_CONFIG = {
    'SERVER': {
        'HOST': '0.0.0.0',
        'PORT': 5000,
        'DEBUG': False
    },
    'OPENAI': {
        'API_KEY': '',  # 需要用户填入
        'MODEL_NAME': 'gpt-3.5-turbo',
        'API_URL': 'https://api.openai.com/v1'
    },
    'DATABASE': {
        'PATH': 'chat.db'
    },
    'WEATHER_API': {
        'URL': 'https://v2.xxapi.cn/api/weatherDetails'
    }
}

# 加载配置
def load_config():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                config = json.load(f)
            # 合并默认配置和用户配置
            for key, value in DEFAULT_CONFIG.items():
                if key not in config:
                    config[key] = value
            return config
        except Exception as e:
            logger.error(f"加载配置文件失败: {e}")
    # 如果配置文件不存在或加载失败，创建默认配置
    with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
        json.dump(DEFAULT_CONFIG, f, ensure_ascii=False, indent=4)
    return DEFAULT_CONFIG

config = load_config()

# 初始化Flask应用
app = Flask(__name__)
app.config['SECRET_KEY'] = 'your-secret-key'
socketio = SocketIO(app, async_mode='threading', cors_allowed_origins="*")

# 数据库相关配置
DB_PATH = config['DATABASE']['PATH']
DB_LOCK = threading.RLock()  # 使用可重入锁提高并发安全性

# 全局变量
online_users = []
sessions = {}
chat_history = []
user_conversation_history = {}
user_conversation_mode = {}
MAX_HISTORY = 1000
MAX_CONVERSATION_HISTORY = 10

# 初始化OpenAI客户端
api_key = config['OPENAI']['API_KEY']
model_name = config['OPENAI']['MODEL_NAME']
api_url = config['OPENAI']['API_URL']

# 只有在API密钥存在时初始化客户端
client = None
if api_key:
    try:
        client = OpenAI(api_key=api_key)
        logger.info("OpenAI客户端初始化成功")
    except Exception as e:
        logger.error(f"OpenAI客户端初始化失败: {e}")
else:
    logger.warning("未提供OpenAI API密钥，AI功能将受限")

# 数据库操作函数
def get_db_connection():
    """获取数据库连接，确保线程安全"""
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row  # 允许按列名访问
        return conn
    except sqlite3.Error as e:
        logger.error(f"获取数据库连接失败: {e}")
        raise

def init_database():
    """初始化数据库表结构"""
    with DB_LOCK:
        try:
            conn = get_db_connection()
            cursor = conn.cursor()
            
            # 创建用户表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            # 为现有表添加password字段（如果不存在）
            cursor.execute("PRAGMA table_info(users)")
            columns = [column[1] for column in cursor.fetchall()]
            if 'password' not in columns:
                cursor.execute("ALTER TABLE users ADD COLUMN password TEXT NOT NULL DEFAULT ''")
            
            # 创建消息表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL,
                    content TEXT NOT NULL,
                    message_type TEXT DEFAULT 'normal',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    mentioned_users TEXT DEFAULT '[]'
                )
            ''')
            
            # 创建对话历史表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS conversation_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            conn.commit()
            conn.close()
            logger.info("数据库初始化完成")
        except sqlite3.Error as e:
            logger.error(f"数据库初始化失败: {e}")
            raise

def save_user_to_db(username):
    """保存用户到数据库"""
    with DB_LOCK:
        try:
            conn = get_db_connection()
            cursor = conn.cursor()
            
            # 使用upsert操作确保用户存在并更新最后在线时间
            cursor.execute(
                "INSERT OR IGNORE INTO users (username) VALUES (?)",
                (username,)
            )
            
            # 更新最后在线时间
            cursor.execute(
                "UPDATE users SET last_seen = CURRENT_TIMESTAMP WHERE username = ?",
                (username,)
            )
            
            conn.commit()
            conn.close()
        except sqlite3.Error as e:
            logger.error(f"保存用户到数据库失败: {e}")
            if 'conn' in locals():
                conn.close()

def save_message_to_db(username, content, message_type='normal', mentioned_users=None):
    """保存消息到数据库"""
    with DB_LOCK:
        try:
            conn = get_db_connection()
            cursor = conn.cursor()
            
            mentioned_users_json = json.dumps(mentioned_users or [])
            cursor.execute(
                "INSERT INTO messages (username, content, message_type, mentioned_users) VALUES (?, ?, ?, ?)",
                (username, content, message_type, mentioned_users_json)
            )
            
            conn.commit()
            conn.close()
        except sqlite3.Error as e:
            logger.error(f"保存消息到数据库失败: {e}")
            if 'conn' in locals():
                conn.close()

def get_messages_from_db(limit=100, offset=0, message_type=None, sender=None):
    """从数据库获取消息记录"""
    messages = []
    with DB_LOCK:
        try:
            conn = get_db_connection()
            cursor = conn.cursor()
            
            query = "SELECT username, content, message_type, created_at, mentioned_users FROM messages WHERE 1=1"
            params = []
            
            if message_type:
                query += " AND message_type = ?"
                params.append(message_type)
            
            if sender:
                query += " AND username = ?"
                params.append(sender)
            
            query += " ORDER BY created_at ASC LIMIT ? OFFSET ?"
            params.extend([limit, offset])
            
            cursor.execute(query, params)
            rows = cursor.fetchall()
            
            for row in rows:
                mentioned_users = json.loads(row['mentioned_users']) if row['mentioned_users'] else []
                messages.append({
                    'username': row['username'],
                    'content': row['content'],
                    'type': row['message_type'],
                    'time': datetime.datetime.fromisoformat(row['created_at']).strftime('%H:%M'),
                    'mentioned_users': mentioned_users
                })
            
            conn.close()
        except sqlite3.Error as e:
            logger.error(f"从数据库获取消息时出错: {e}")
            if 'conn' in locals():
                conn.close()
    return messages

def save_conversation_history(username, role, content):
    """保存对话历史到数据库（用于川小农对话）"""
    with DB_LOCK:
        try:
            conn = get_db_connection()
            cursor = conn.cursor()
            
            # 先保存用户（如果不存在）
            save_user_to_db(username)
            
            # 保存对话记录
            cursor.execute(
                "INSERT INTO conversation_history (username, role, content) VALUES (?, ?, ?)",
                (username, role, content)
            )
            
            # 限制每个用户的对话历史记录数量
            cursor.execute(
                "DELETE FROM conversation_history WHERE username = ? AND id NOT IN "
                "(SELECT id FROM conversation_history WHERE username = ? ORDER BY created_at DESC LIMIT ?)",
                (username, username, MAX_CONVERSATION_HISTORY)
            )
            
            conn.commit()
            conn.close()
        except sqlite3.Error as e:
            logger.error(f"保存对话历史到数据库时出错: {e}")
            if 'conn' in locals():
                conn.rollback()
                conn.close()

def get_conversation_history(username):
    """从数据库获取用户的对话历史"""
    with DB_LOCK:
        history = []
        try:
            conn = get_db_connection()
            cursor = conn.cursor()
            
            cursor.execute(
                "SELECT role, content, created_at FROM conversation_history WHERE username = ? ORDER BY created_at ASC",
                (username,)
            )
            rows = cursor.fetchall()
            
            for row in rows:
                history.append({
                    'role': row['role'],
                    'content': row['content']
                })
            
            conn.close()
        except sqlite3.Error as e:
            logger.error(f"从数据库获取对话历史时出错: {e}")
            if 'conn' in locals():
                conn.close()
        return history

# Flask路由
@app.route('/')
def index():
    """登录页面"""
    try:
        return render_template('login.html')
    except Exception as e:
        logger.error(f"渲染登录页面失败: {e}")
        return render_template('login.html', error="页面加载失败")

@app.route('/register')
def register():
    """注册页面"""
    try:
        return render_template('register.html')
    except Exception as e:
        logger.error(f"渲染注册页面失败: {e}")
        return render_template('register.html', error="页面加载失败")

@app.route('/register', methods=['POST'])
def register_post():
    """处理用户注册"""
    try:
        username = request.form.get('username').strip()
        password = request.form.get('password').strip()
        confirm_password = request.form.get('confirm_password').strip()
        
        # 验证输入
        if not username or not password:
            return render_template('register.html', error="用户名和密码不能为空")
        
        if password != confirm_password:
            return render_template('register.html', error="两次输入的密码不一致")
        
        if len(password) < 6:
            return render_template('register.html', error="密码长度不能少于6位")
        
        # 检查用户名是否已存在
        with DB_LOCK:
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute("SELECT id FROM users WHERE username = ?", (username,))
            existing_user = cursor.fetchone()
            
            if existing_user:
                conn.close()
                return render_template('register.html', error="用户名已存在")
            
            # 创建新用户
            hashed_password = generate_password_hash(password)
            cursor.execute("INSERT INTO users (username, password) VALUES (?, ?)", (username, hashed_password))
            conn.commit()
            conn.close()
        
        return redirect(url_for('login'))
    except Exception as e:
        logger.error(f"用户注册失败: {e}")
        return render_template('register.html', error="注册失败，请稍后重试")

@app.route('/login', methods=['POST'])
def login_post():
    """处理用户登录"""
    try:
        username = request.form.get('username').strip()
        password = request.form.get('password').strip()
        
        # 验证输入
        if not username or not password:
            return render_template('login.html', error="用户名和密码不能为空")
        
        # 检查用户是否存在
        with DB_LOCK:
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute("SELECT id, password FROM users WHERE username = ?", (username,))
            user = cursor.fetchone()
            conn.close()
        
        if not user or not check_password_hash(user['password'], password):
            return render_template('login.html', error="用户名或密码错误")
        
        # 检查用户名是否已在线
        if username in online_users:
            return render_template('login.html', error="该用户已在线")
        
        # 设置会话
        session['username'] = username
        
        return render_template('chat.html', username=username, history=chat_history)
    except Exception as e:
        logger.error(f"用户登录失败: {e}")
        return render_template('login.html', error="登录失败，请稍后重试")

@app.route('/chat')
def chat():
    """聊天室页面"""
    try:
        # 检查用户是否已登录
        username = session.get('username')
        if not username:
            return redirect(url_for('index'))
        
        # 确保用户名不在在线列表中（防止重复登录）
        if username in online_users:
            session.pop('username', None)
            return render_template('login.html', error="该用户已在线")
        
        return render_template('chat.html', username=username, history=chat_history)
    except Exception as e:
        logger.error(f"渲染聊天室页面失败: {e}")
        return redirect(url_for('index'))

@app.route('/api/check_username', methods=['POST'])
def check_username():
    """检查用户名是否已存在"""
    try:
        data = request.json
        username = data.get('username')
        
        # 检查数据库中是否已存在该用户名
        with DB_LOCK:
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute("SELECT id FROM users WHERE username = ?", (username,))
            existing_user = cursor.fetchone()
            conn.close()
        
        return jsonify({'available': not existing_user})
    except Exception as e:
        logger.error(f"检查用户名失败: {e}")
        return jsonify({'error': '服务器错误'}), 500

@app.route('/api/history/messages', methods=['GET'])
def get_history_messages():
    """获取历史消息记录"""
    try:
        # 获取查询参数
        message_type = request.args.get('type', 'all')
        limit = int(request.args.get('limit', 100))
        offset = int(request.args.get('offset', 0))
        
        # 获取历史消息
        filter_type = None if message_type == 'all' else message_type
        messages = get_messages_from_db(limit=limit, offset=offset, message_type=filter_type)
        return jsonify({'success': True, 'messages': messages})
    except Exception as e:
        logger.error(f"获取历史消息错误: {e}")
        return jsonify({'success': False, 'error': '服务器错误'})

@app.route('/api/history/user/<username>', methods=['GET'])
def get_user_history(username):
    """获取指定用户的消息记录"""
    try:
        messages = get_messages_from_db(limit=100, offset=0, sender=username)
        return jsonify({'success': True, 'messages': messages})
    except Exception as e:
        logger.error(f"获取用户历史消息错误: {e}")
        return jsonify({'success': False, 'error': '服务器错误'})

# Socket.IO事件处理
@socketio.on('connect')
def handle_connect():
    """处理客户端连接"""
    logger.info(f"客户端连接，会话ID: {request.sid}")

@socketio.on('disconnect')
def handle_disconnect():
    """处理客户端断开连接"""
    sid = request.sid
    username = None
    
    # 安全地从sessions中查找断开连接的用户
    for user, session_sid in list(sessions.items()):
        if session_sid == sid:
            username = user
            break
    
    if username:
        try:
            # 从会话和在线用户列表中移除
            with DB_LOCK:  # 使用锁确保线程安全
                if username in sessions:
                    del sessions[username]
                if username in online_users:
                    online_users.remove(username)
            
            logger.info(f'用户 {username} 已下线')
            
            # 离开聊天室
            leave_room('chat_room')
            
            # 广播用户下线消息
            system_message = {
                'type': 'system',
                'content': f'{username} 离开了聊天室',
                'time': datetime.datetime.now().strftime('%H:%M')
            }
            
            with DB_LOCK:
                chat_history.append(system_message)
                if len(chat_history) > MAX_HISTORY:
                    chat_history.pop(0)
            
            # 保存系统消息到数据库
            save_message_to_db('system', system_message['content'], 'system')
            
            # 广播用户离开和更新用户列表
            emit('user_left', {
                'user': username,
                'users': online_users.copy()
            }, broadcast=True)
            emit('new_message', system_message, room='chat_room', broadcast=True)
        except Exception as e:
            logger.error(f"处理用户 {username} 断开连接时出错: {e}")

@socketio.on('request_users')
def handle_request_users():
    """处理客户端请求在线用户列表"""
    try:
        emit('update_users', {'users': online_users.copy()})
    except Exception as e:
        logger.error(f"处理用户列表请求时出错: {e}")

@socketio.on('join')
def handle_join(data):
    """处理用户加入聊天室"""
    try:
        username = data['username']
        
        # 记录用户会话信息，确保线程安全
        with DB_LOCK:
            sessions[username] = request.sid
            online_users.append(username)
        
        # 将用户保存到数据库
        save_user_to_db(username)
        
        # 加入聊天室
        join_room('chat_room')
        
        # 发送欢迎消息
        system_message = {
            'type': 'system',
            'content': f'{username} 加入了聊天室',
            'time': datetime.datetime.now().strftime('%H:%M')
        }
        
        with DB_LOCK:
            chat_history.append(system_message)
            if len(chat_history) > MAX_HISTORY:
                chat_history.pop(0)
        
        # 保存系统消息到数据库
        save_message_to_db('system', system_message['content'], 'system')
        
        logger.info(f'用户 {username} 加入了聊天室')
        
        # 广播欢迎消息和用户列表更新
        emit('user_joined', {
            'user': username,
            'users': online_users.copy()
        }, broadcast=True)
        emit('new_message', system_message, room='chat_room', broadcast=True)
        
        # 发送历史消息给新用户
        emit('chat_history', chat_history)
    except Exception as e:
        logger.error(f"处理用户加入聊天室时出错: {e}")
        emit('error', {'message': '加入聊天室失败'}, to=request.sid)

# 功能处理函数
user_weather_state = {}

def handle_weather_command(username, content=None):
    """处理天气查询命令"""
    # 全局字典用于跟踪用户的查询状态
    global user_weather_state
    
    if not user_weather_state:
        user_weather_state = {}
    
    # 检查用户是否处于等待城市输入的状态
    if username in user_weather_state and user_weather_state[username] == 'waiting_for_city':
        # 用户已提供城市，直接进行天气查询
        city = content.strip() if content else ''
        if city:
            # 查询完成后重置状态
            user_weather_state.pop(username, None)
            return fetch_weather_info(city)
        else:
            return f"@{username} 请输入有效的城市名称。"
    
    # 首次接收到@天气命令
    user_weather_state[username] = 'waiting_for_city'
    return f"@{username} 请输入城市名称，我将为您查询天气信息。"

def fetch_weather_info(city):
    """从API获取天气信息"""
    try:
        # 使用wttr.in API（免费且无需密钥）
        url = f"https://wttr.in/{city}?format=j1"
        
        response = requests.get(url, timeout=10)
        
        if response.status_code == 200:
            data = response.json()
            
            # 处理API返回数据
            current_condition = data.get('current_condition', [{}])[0]
            city_name = data.get('nearest_area', [{}])[0].get('areaName', [{}])[0].get('value', city)
            temperature = current_condition.get('temp_C', '--')
            weather_desc = current_condition.get('weatherDesc', [{}])[0].get('value', '--')
            humidity = current_condition.get('humidity', '--')
            wind_dir = current_condition.get('windDir16Point', '--')
            wind_speed = current_condition.get('windspeedKmph', '--')
            update_time = current_condition.get('observation_time', '--')
            
            return f"🌤️ {city_name}天气信息：\n" + \
                   f"温度：{temperature}°C\n" + \
                   f"湿度：{humidity}%\n" + \
                   f"天气状况：{weather_desc}\n" + \
                   f"风向：{wind_dir}\n" + \
                   f"风力：{wind_speed} km/h\n" + \
                   f"更新时间：{update_time}"
        else:
            return f"请求天气API失败，状态码：{response.status_code}"
    except requests.RequestException as e:
        logger.error(f"天气API请求异常: {e}")
        return f"获取天气信息时遇到网络问题，请稍后再试。"
    except Exception as e:
        logger.error(f"获取天气信息时出错：{e}")
        return f"获取天气信息时出错，请稍后再试。"

def is_about_sichuan_agri(content):
    """检查内容是否与四川农业大学相关"""
    keywords = ['川农', '四川农大', '四川农业大学', '成都校区', '雅安校区', '都江堰校区', '校长', '历史', '专业', '分数线', '排名']
    for keyword in keywords:
        if keyword in content:
            return True
    return False

def answer_sichuan_agri_question(question):
    """回答四川农业大学相关问题"""
    # 预定义一些常见问题和答案
    qa_pairs = {
        '川农有几个校区': '四川农业大学有三个校区：成都校区、雅安校区和都江堰校区。',
        '川农校长是谁': '四川农业大学现任校长是吴德。',
        '川农历史': '四川农业大学始建于1906年，前身是四川通省农业学堂，是我国最早的农业高等院校之一。',
        '川农优势专业': '川农的优势专业包括动物医学、作物学、畜牧学、林学、农业资源与环境等。',
        '川农排名': '四川农业大学是国家"双一流"建设高校，在全国农林类高校中排名前列。',
        '川农分数线': '川农的录取分数线因年份、省份和专业不同而有所差异，建议关注学校官方网站获取最新信息。'
    }
    
    # 匹配预定义问题
    for key, answer in qa_pairs.items():
        if key in question:
            return answer
    
    # 通用回答
    return '四川农业大学是一所有着悠久历史和优秀传统的农林类高校，欢迎你报考我们学校！'

def generate_classic_poem(content):
    """生成七言风格的古诗"""
    # 随机生成一些与内容相关或通用的七言诗句
    poems = [
        '川农校园春意浓，莘莘学子志向鸿。\n书山有路勤为径，学海无涯苦作舟。',
        '锦城四月好风光，川农园内百花香。\n青春岁月莫虚度，奋斗人生最辉煌。',
        '雅安多山雾气蒙，求学问道在川农。\n艰辛求索终有获，功成必定在其中。',
        '都江堰水润天府，川农学子多奇志。\n寒窗苦读十余载，金榜题名正当时。',
        '农林学府育英才，川农精神代代传。\n振兴乡村担使命，科技兴农谱新篇。'
    ]
    
    # 根据关键词选择更匹配的诗句
    if '春天' in content or '春' in content:
        return poems[0]
    elif '校园' in content or '学校' in content:
        return poems[1]
    elif '雅安' in content:
        return poems[2]
    elif '都江堰' in content:
        return poems[3]
    else:
        # 随机选择一首
        return random.choice(poems)

def generate_school_notice(content):
    """生成学校通知"""
    # 提取通知主题
    title_match = re.search(r'关于(.+?)的通知', content)
    if title_match:
        title = title_match.group(1)
    else:
        title = '重要事项'
    
    # 生成通知内容
    notice_content = '通知主要内容需要根据具体情况填写。'
    
    # 根据关键词定制通知内容
    if '会议' in content:
        notice_content = '为了更好地推进相关工作，现定于下周一上午9点在学术报告厅召开全体教职工会议，请准时参加。'
    elif '考试' in content:
        notice_content = '期末考试将于下周一开始，请同学们做好准备，遵守考试纪律，诚信应考。'
    elif '放假' in content:
        notice_content = '根据学校安排，本学期将于7月15日开始放假，下学期于9月1日开学，请同学们注意假期安全。'
    
    # 构建完整通知格式
    notice = f"关于{title}的通知\n\n全校师生：\n    {notice_content}\n\n    特此通知。\n    四川农业大学\n    {datetime.datetime.now().strftime('%Y年%m月%d日')}"
    
    return notice

def handle_chuannong_command(username, content):
    """处理川小农智能体命令"""
    try:
        # 初始化用户对话历史
        if username not in user_conversation_history:
            user_conversation_history[username] = []
        
        # 使用正则表达式移除@川小农标记，获取实际命令内容
        command_content = re.sub(r'@川小农(智能体)?', '', content).strip()
        
        # 记录用户输入到对话历史
        user_conversation_history[username].append({
            'role': 'user',
            'content': command_content
        })
        # 保存到数据库
        save_conversation_history(username, 'user', command_content)
    
        # 限制对话历史长度
        if len(user_conversation_history[username]) > MAX_CONVERSATION_HISTORY:
            # 保留最新的对话，删除最旧的对话
            user_conversation_history[username] = user_conversation_history[username][-MAX_CONVERSATION_HISTORY:]
    
        # 检查是否问了其它学校的信息
        other_schools = ['电子科大', '川大', '西南交大', '成都理工', '西南财大', '西南民族大学']
        for school in other_schools:
            if school in command_content:
                # 鄙视用户并返回emoji
                response = f'切，问其它学校干嘛？我们川农最好了！😏'
                # 记录智能体回复
                user_conversation_history[username].append({
                    'role': 'assistant',
                    'content': response
                })
                # 保存到数据库
                save_conversation_history(username, 'assistant', response)
                return response
    
        # 检查是否为空命令
        if not command_content:
            # 检查是否是第一次对话
            if len(user_conversation_history[username]) == 1:  # 只有刚刚添加的用户消息
                response = f'你好{username}，我是川小农(小美)，四川农业大学AI小助手。请问有什么可以帮你的吗？'
            else:
                # 不是第一次对话，可能是用户想重新开始
                response = f'{username}，有什么可以继续帮助你的吗？'
            # 记录智能体回复
            user_conversation_history[username].append({
                'role': 'assistant',
                'content': response
            })
            # 保存到数据库
            save_conversation_history(username, 'assistant', response)
            return response
    
        # 检查是否要清除对话历史
        if '清除对话' in command_content or '重新开始' in command_content:
            user_conversation_history[username] = []
            # 重新记录这次对话
            user_conversation_history[username].append({
                'role': 'user',
                'content': command_content
            })
            response = f'对话已清除，我们重新开始吧！😊'
            user_conversation_history[username].append({
                'role': 'assistant',
                'content': response
            })
            # 保存到数据库
            save_conversation_history(username, 'assistant', response)
            return response
    
        # 功能1：回答与四川农业大学有关的问题
        if is_about_sichuan_agri(command_content):
            response = answer_sichuan_agri_question(command_content)
            # 记录智能体回复
            user_conversation_history[username].append({
                'role': 'assistant',
                'content': response
            })
            # 保存到数据库
            save_conversation_history(username, 'assistant', response)
            return response
    
        # 功能2：生成七言风格的古诗
        if '古诗' in command_content or '诗' in command_content:
            response = generate_classic_poem(command_content)
            # 记录智能体回复
            user_conversation_history[username].append({
                'role': 'assistant',
                'content': response
            })
            # 保存到数据库
            save_conversation_history(username, 'assistant', response)
            return response
    
        # 功能3：生成学校通知
        if '通知' in command_content:
            response = generate_school_notice(command_content)
            # 记录智能体回复
            user_conversation_history[username].append({
                'role': 'assistant',
                'content': response
            })
            # 保存到数据库
            save_conversation_history(username, 'assistant', response)
            return response
        
        # 调用AI大模型获取回复
        if client:
            try:
                # 构建system prompt，设置角色定位
                system_prompt = "你是川小农，四川农业大学的AI小助手。你的任务是友好地回答用户的问题，特别是关于四川农业大学的问题。请使用简洁明了的语言，语气要亲切活泼。"
                
                # 准备消息列表
                messages = [
                    {"role": "system", "content": system_prompt}
                ]
                
                # 添加历史对话（如果有）
                for msg in user_conversation_history[username]:
                    messages.append(msg)
                
                # 调用OpenAI API
                completion = client.chat.completions.create(
                    model=model_name,
                    messages=messages,
                    max_tokens=1000,
                    temperature=0.7,
                    top_p=0.9,
                    frequency_penalty=0,
                    presence_penalty=0
                )
                
                # 获取AI回复
                response = completion.choices[0].message.content.strip()
                
            except Exception as api_error:
                logger.error(f"调用AI大模型API时发生错误: {api_error}")
                # 处理API错误，使用备用回复
                response = f"抱歉{username}，我的思考系统暂时有点问题。请稍后再试吧！"
        else:
            # 当没有OpenAI客户端时的备用回复
            response = f"抱歉{username}，AI服务暂不可用。请检查API配置。"
    
        # 记录智能体回复
        user_conversation_history[username].append({
            'role': 'assistant',
            'content': response
        })
        # 保存到数据库
        save_conversation_history(username, 'assistant', response)
        
        return response
    
    except Exception as e:
        # 捕获所有异常，确保函数总是返回一个响应
        logger.error(f"处理@川小农命令时发生错误: {e}")
        error_response = f"抱歉，我在处理您的请求时遇到了一些问题。请稍后再试。"
        # 即使出错，也要记录到对话历史
        if username in user_conversation_history:
            user_conversation_history[username].append({
                'role': 'assistant',
                'content': error_response
            })
        return error_response

@socketio.on('send_message')
def handle_message(data):
    """处理发送消息"""
    try:
        username = data.get('username')
        content = data.get('content', '').strip()
        
        if not username or not content:
            return  # 无效消息，忽略
        
        # 处理emoji
        content = emoji.emojize(content, language='alias')
        
        # 更新用户最后在线时间
        try:
            save_user_to_db(username)  # 重用此函数更新最后在线时间
        except Exception as e:
            logger.warning(f"更新用户在线时间失败: {e}")
        
        # 初始化消息相关变量
        mentioned_users = []
        message_type = 'normal'
        
        # 首先检查用户是否处于等待城市输入的状态
        is_waiting_city = username in user_weather_state and user_weather_state[username] == 'waiting_for_city'
        
        # 处理@用户
        words = content.split()
        for word in words:
            if word.startswith('@') and len(word) > 1:
                mentioned_user = word[1:]
                if mentioned_user in online_users:
                    mentioned_users.append(mentioned_user)
                # 识别@电影命令
                elif mentioned_user == '电影':
                    mentioned_users.append(mentioned_user)
        
        # 使用正则表达式检查是否包含@川小农命令
        is_chuannong_command = bool(re.search(r'@川小农(智能体)?', content))
        
        # 检查用户是否处于与川小农的持续对话模式
        in_conversation = user_conversation_mode.get(username, False)
        
        # 检查是否要结束对话
        is_end_command = False
        if in_conversation and content == '结束':
            # 退出持续对话模式
            user_conversation_mode[username] = False
            is_end_command = True
            logger.info(f"用户 {username} 结束了与川小农的对话")
        
        if is_chuannong_command:
            message_type = 'command'
            logger.info(f"检测到@川小农命令: {content} 来自用户: {username}")
            # 设置用户为持续对话模式
            user_conversation_mode[username] = True
            logger.info(f"用户 {username} 进入与川小农的持续对话模式")
        
        message = {
            'type': message_type,
            'username': username,
            'content': content,
            'time': datetime.datetime.now().strftime('%H:%M'),
            'mentioned_users': mentioned_users
        }
        
        # 添加消息到历史记录，确保线程安全
        with DB_LOCK:
            chat_history.append(message)
            if len(chat_history) > MAX_HISTORY:
                chat_history.pop(0)
        
        # 保存消息到数据库
        save_message_to_db(username, content, message_type, mentioned_users)
        
        # 广播用户的原始消息（无论是否是命令）
        emit('new_message', message, broadcast=True)
        
        # 处理特殊命令
        
        # 0. 优先处理等待城市输入的用户请求
        if is_waiting_city:
            try:
                # 调用天气查询函数
                weather_info = handle_weather_command(username, content)
                
                # 发送天气信息回复
                if weather_info:
                    weather_message = {
                        'type': 'normal',
                        'username': '天气助手',
                        'content': weather_info,
                        'time': datetime.datetime.now().strftime('%H:%M'),
                        'mentioned_users': []
                    }
                    
                    with DB_LOCK:
                        chat_history.append(weather_message)
                        if len(chat_history) > MAX_HISTORY:
                            chat_history.pop(0)
                    
                    emit('new_message', weather_message, broadcast=True)
            except Exception as e:
                logger.error(f"处理天气查询时出错: {e}")
        
        # 1. 处理@电影命令
        elif '电影' in mentioned_users:
            try:
                # 提取URL，支持更多格式，包括被反引号包围的URL
                url_pattern = r'(https?://[^\s`]+)'
                url_match = re.search(url_pattern, content)
                if url_match:
                    movie_url = url_match.group(1)
                    # 使用jx.m3u8.tv解析服务
                    iframe_src = f'https://jx.m3u8.tv/jiexi/?url={movie_url}'
                    
                    # 生成iframe HTML代码
                    iframe_html = f'<iframe src="{iframe_src}" width="480" height="270" frameborder="0" allowfullscreen sandbox="allow-scripts allow-same-origin allow-popups allow-forms" style="max-width: 100%; border-radius: 4px;"></iframe>'
                    
                    # 创建系统消息，包含iframe
                    system_message = {
                        'type': 'normal',
                        'username': '系统',
                        'content': f'{username} 分享了一个电影链接:<br>{iframe_html}',
                        'time': datetime.datetime.now().strftime('%H:%M'),
                        'mentioned_users': []
                    }
                    
                    # 添加到历史并广播
                    with DB_LOCK:
                        chat_history.append(system_message)
                        if len(chat_history) > MAX_HISTORY:
                            chat_history.pop(0)
                    
                    emit('new_message', system_message, broadcast=True)
            except Exception as e:
                logger.error(f"处理电影命令时出错: {e}")
        
        # 2. 处理@天气命令
        elif '@天气' in content or '天气' in mentioned_users:
            try:
                # 调用天气查询函数
                weather_info = handle_weather_command(username, content)
                
                # 发送天气信息回复
                if weather_info:
                    weather_message = {
                        'type': 'normal',
                        'username': '天气助手',
                        'content': weather_info,
                        'time': datetime.datetime.now().strftime('%H:%M'),
                        'mentioned_users': []
                    }
                    
                    with DB_LOCK:
                        chat_history.append(weather_message)
                        if len(chat_history) > MAX_HISTORY:
                            chat_history.pop(0)
                    
                    emit('new_message', weather_message, broadcast=True)
            except Exception as e:
                logger.error(f"处理天气命令时出错: {e}")
        
        # 3. 处理川小农响应
        elif (is_chuannong_command or (in_conversation and not is_end_command)):
            try:
                # 调用川小农智能体处理函数
                response = handle_chuannong_command(username, content)
                
                # 发送川小农的回复
                if response:
                    bot_message = {
                        'type': 'normal',
                        'username': '川小农',
                        'content': response,
                        'time': datetime.datetime.now().strftime('%H:%M'),
                        'mentioned_users': []
                    }
                    
                    with DB_LOCK:
                        chat_history.append(bot_message)
                        if len(chat_history) > MAX_HISTORY:
                            chat_history.pop(0)
                    
                    emit('new_message', bot_message, broadcast=True)
            except Exception as e:
                logger.error(f"处理川小农响应时出错: {e}")
        
        # 4. 处理结束对话的回复
        elif is_end_command:
            try:
                bot_message = {
                    'type': 'normal',
                    'username': '川小农',
                    'content': f'很高兴与你交流，{username}！如果还有其他问题，随时@我哦！👋',
                    'time': datetime.datetime.now().strftime('%H:%M'),
                    'mentioned_users': []
                }
                
                with DB_LOCK:
                    chat_history.append(bot_message)
                    if len(chat_history) > MAX_HISTORY:
                        chat_history.pop(0)
                
                emit('new_message', bot_message, broadcast=True)
            except Exception as e:
                logger.error(f"处理结束对话回复时出错: {e}")
                
    except Exception as e:
        logger.error(f"处理消息时出错: {e}")
        # 尝试向发送者发送错误消息
        try:
            emit('error', {'message': '处理消息时出现错误'}, to=request.sid)
        except:
            pass

# 主函数
def main():
    """主函数，初始化数据库并启动服务器"""
    try:
        # 初始化数据库
        init_database()
        
        # 获取本机IP地址
        import socket
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(('8.8.8.8', 80))
            local_ip = s.getsockname()[0]
            s.close()
        except:
            local_ip = 'localhost'
        
        host = config['SERVER']['HOST']
        port = config['SERVER']['PORT']
        debug = config['SERVER']['DEBUG']
        
        logger.info(f'服务器启动在: http://{local_ip}:{port}')
        logger.info(f'也可访问: http://localhost:{port}')
        
        # 启动服务器
        socketio.run(app, host=host, port=port, debug=debug, use_reloader=False)
    
    except KeyboardInterrupt:
        logger.info("服务器被用户中断")
    except Exception as e:
        logger.error(f"服务器启动失败: {e}")
        raise

if __name__ == '__main__':
    main()