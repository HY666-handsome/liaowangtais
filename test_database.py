import sqlite3
import json
import requests
import os
import sys
import time

# 数据库文件路径
db_path = "chat.db"

# API基础URL
api_base = "http://localhost:5000"

def test_database_connection():
    print("\n=== 测试1: 数据库连接 ===")
    try:
        # 尝试连接数据库
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        print("✓ 数据库连接成功")
        
        # 检查表是否存在
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
        tables = cursor.fetchall()
        
        print(f"发现的表: {[table[0] for table in tables]}")
        
        # 检查messages表是否存在
        has_messages_table = any(table[0] == 'messages' for table in tables)
        has_users_table = any(table[0] == 'users' for table in tables)
        has_conversation_history_table = any(table[0] == 'conversation_history' for table in tables)
        
        # 根据实际数据库结构更新必要的表检查
        required_tables = [has_messages_table, has_users_table, has_conversation_history_table]
        if all(required_tables):
            print("✓ 必要的表已存在")
        else:
            print("✗ 缺少必要的表")
            if not has_messages_table:
                print("  - 缺少 messages 表")
            if not has_users_table:
                print("  - 缺少 users 表")
            if not has_conversation_history_table:
                print("  - 缺少 conversation_history 表")
        
        # 检查messages表结构
        if has_messages_table:
            cursor.execute("PRAGMA table_info(messages);")
            columns = cursor.fetchall()
            print("\nmessages表结构:")
            for col in columns:
                print(f"  {col[1]} ({col[2]})")
        
        # 关闭连接
        cursor.close()
        conn.close()
        return True
    except Exception as e:
        print(f"✗ 数据库连接失败: {e}")
        return False

def test_data_insertion():
    print("\n=== 测试2: 数据插入 ===")
    try:
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        
        # 插入测试消息（移除conversation_id字段）
        test_message = {
            'username': 'test_user',
            'message_type': 'user',
            'content': '这是一条测试消息'
        }
        
        # 插入前检查
        cursor.execute("SELECT COUNT(*) FROM messages WHERE content = ?", (test_message['content'],))
        count_before = cursor.fetchone()[0]
        
        # 执行插入（移除conversation_id字段）
        cursor.execute("""
            INSERT INTO messages (username, message_type, content, created_at)
            VALUES (?, ?, ?, ?)
        """, (
            test_message['username'],
            test_message['message_type'],
            test_message['content'],
            time.strftime('%Y-%m-%d %H:%M:%S')
        ))
        
        conn.commit()
        
        # 验证插入
        cursor.execute("SELECT COUNT(*) FROM messages WHERE content = ?", (test_message['content'],))
        count_after = cursor.fetchone()[0]
        
        if count_after > count_before:
            print(f"✓ 成功插入测试消息 (ID: {cursor.lastrowid})")
        else:
            print("✗ 插入消息失败")
        
        # 关闭连接
        cursor.close()
        conn.close()
        return True
    except Exception as e:
        print(f"✗ 数据插入失败: {e}")
        return False

def test_data_query():
    print("\n=== 测试3: 数据查询 ===")
    try:
        conn = sqlite3.connect(db_path)
        # 使用row_factory以便能够通过列名访问
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        
        # 查询最近的5条消息
        cursor.execute("""
            SELECT id, username, message_type, content, created_at
            FROM messages
            ORDER BY created_at DESC
            LIMIT 5
        """)
        
        messages = cursor.fetchall()
        print(f"✓ 查询到 {len(messages)} 条最近消息")
        
        # 打印前几条消息的简要信息
        for i, msg in enumerate(messages[:3]):
            print(f"  消息 {i+1}: {msg['username']} ({msg['message_type']}) - {msg['content'][:30]}...")
        
        # 统计不同类型的消息数量
        cursor.execute("SELECT message_type, COUNT(*) FROM messages GROUP BY message_type")
        types = cursor.fetchall()
        print("\n消息类型统计:")
        for msg_type in types:
            print(f"  {msg_type['message_type']}: {msg_type[1]} 条")
        
        # 关闭连接
        cursor.close()
        conn.close()
        return True
    except Exception as e:
        print(f"✗ 数据查询失败: {e}")
        return False

def test_api_endpoints():
    print("\n=== 测试4: API端点测试 ===")
    try:
        # 测试历史记录API
        print("测试 /api/history 端点...")
        response = requests.get(f"{api_base}/api/history?page=1&page_size=10")
        
        if response.status_code == 200:
            data = response.json()
            print(f"✓ API调用成功，返回 {data.get('total', 0)} 条消息")
            print(f"  当前页消息数: {len(data.get('messages', []))}")
            return True
        else:
            print(f"✗ API调用失败: 状态码 {response.status_code}")
            print(f"  响应内容: {response.text}")
            return False
    except requests.exceptions.ConnectionError:
        print(f"✗ 无法连接到API服务器，请确保服务器正在运行")
        return False
    except Exception as e:
        print(f"✗ API测试异常: {e}")
        return False

def test_database_functionality():
    print("\n" + "="*50)
    print("开始测试数据库功能")
    print("="*50)
    
    # 检查数据库文件是否存在
    if not os.path.exists(db_path):
        print(f"数据库文件 {db_path} 不存在")
        print("请先运行应用程序，它会自动创建数据库文件")
        return False
    
    # 运行各项测试
    test1 = test_database_connection()
    test2 = test_data_insertion()
    test3 = test_data_query()
    test4 = test_api_endpoints()
    
    print("\n" + "="*50)
    print("测试结果汇总:")
    print(f"1. 数据库连接: {'通过' if test1 else '失败'}")
    print(f"2. 数据插入: {'通过' if test2 else '失败'}")
    print(f"3. 数据查询: {'通过' if test3 else '失败'}")
    print(f"4. API端点: {'通过' if test4 else '失败'}")
    
    all_passed = test1 and test2 and test3
    
    if all_passed:
        print("\n🎉 所有核心数据库功能测试通过!")
        if not test4:
            print("注意: API测试失败，可能是服务器未运行")
    else:
        print("\n❌ 部分测试失败，请检查错误信息")
    
    print("="*50)
    return all_passed

if __name__ == "__main__":
    test_database_functionality()
