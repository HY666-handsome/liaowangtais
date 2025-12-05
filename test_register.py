#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
测试注册功能是否正常工作
"""

import requests
import sys

# 测试注册功能
def test_register(username, password):
    """测试用户注册功能"""
    print(f"\n测试注册用户: {username}")
    
    # 构造注册请求
    register_url = 'http://localhost:5000/register'
    register_data = {
        'username': username,
        'password': password,
        'confirm_password': password
    }
    
    try:
        response = requests.post(register_url, data=register_data, allow_redirects=False)
        
        print(f"注册请求响应码: {response.status_code}")
        print(f"响应头: {dict(response.headers)}")
        
        if response.status_code == 302 and response.headers.get('Location') == '/login':
            print("✅ 注册成功！用户已创建并成功重定向到登录页")
            return True
        elif response.status_code == 200:
            print("❌ 注册失败，服务器返回了注册页面")
            print(f"响应内容长度: {len(response.text)} 字符")
            # 检查是否包含错误信息
            if '用户名已存在' in response.text:
                print("错误原因: 用户名已存在")
            elif '密码长度不足' in response.text:
                print("错误原因: 密码长度不足")
            elif '密码不一致' in response.text:
                print("错误原因: 两次输入的密码不一致")
            else:
                print("错误原因: 未知，请查看响应内容")
            return False
        else:
            print(f"❌ 注册失败，响应码异常: {response.status_code}")
            return False
    
    except Exception as e:
        print(f"❌ 注册请求发生异常: {e}")
        return False

# 测试登录功能（验证注册的用户是否可以登录）
def test_login(username, password):
    """测试用户登录功能"""
    print(f"\n测试登录用户: {username}")
    
    login_url = 'http://localhost:5000/login'
    login_data = {
        'username': username,
        'password': password
    }
    
    try:
        response = requests.post(login_url, data=login_data, allow_redirects=False)
        
        print(f"登录请求响应码: {response.status_code}")
        
        if response.status_code == 302 and response.headers.get('Location') == '/chat':
            print("✅ 登录成功！用户已登录并成功重定向到聊天页")
            return True
        elif response.status_code == 200:
            print("❌ 登录失败，服务器返回了登录页面")
            if '用户名或密码错误' in response.text:
                print("错误原因: 用户名或密码错误")
            return False
        else:
            print(f"❌ 登录失败，响应码异常: {response.status_code}")
            return False
    
    except Exception as e:
        print(f"❌ 登录请求发生异常: {e}")
        return False

if __name__ == "__main__":
    print("=== 注册功能测试 ===")
    
    # 测试用例1：正常注册和登录
    test_username = "testuser2"
    test_password = "password123"
    
    # 先尝试注册
    register_success = test_register(test_username, test_password)
    
    if register_success:
        # 如果注册成功，尝试登录
        test_login(test_username, test_password)
    
    # 测试用例2：测试密码不一致
    print("\n=== 测试密码不一致情况 ===")
    test_username2 = "testuser2"
    register_url = 'http://localhost:5000/register'
    register_data = {
        'username': test_username2,
        'password': "password123",
        'confirm_password': "password456"
    }
    
    try:
        response = requests.post(register_url, data=register_data, allow_redirects=False)
        if response.status_code == 200 and '密码不一致' in response.text:
            print("✅ 密码不一致测试通过，服务器正确返回了错误信息")
        else:
            print("❌ 密码不一致测试失败")
    except Exception as e:
        print(f"❌ 密码不一致测试发生异常: {e}")
    
    print("\n=== 测试完成 ===")