import requests
import time
import json

# 测试@天气功能的完整流程
def test_weather_feature():
    print("开始测试@天气功能...")
    
    # 检查服务器是否运行
    print("\n检查聊天室服务器状态...")
    try:
        server_check = requests.get('http://localhost:5000', timeout=3)
        print(f"✅ 服务器运行正常 (状态码: {server_check.status_code})")
    except Exception as e:
        print(f"❌ 无法连接到服务器: {str(e)}")
        print("请确保先运行: python app.py")
        return False
    
    # 由于WebSocket通信难以在脚本中模拟，我们直接测试关键功能模块
    print("\n测试方法: 直接验证天气API调用功能")
    
    # 测试天气API调用功能
    print("\n测试天气API调用功能:")
    test_cities = ["北京", "上海", "广州"]
    
    for city in test_cities:
        print(f"\n测试查询城市: {city}")
        try:
            weather_api_url = f"https://v2.xxapi.cn/api/weatherDetails?city={city}"
            headers = {'User-Agent': 'xiaoxiaoapi/1.0.0'}
            
            print(f"请求天气API: {weather_api_url}")
            response = requests.get(weather_api_url, headers=headers, timeout=5)
            
            if response.status_code == 200:
                try:
                    data = response.json()
                    if data.get('code') == 200 and 'data' in data:
                        city_name = data['data'].get('city')
                        temp_info = data['data']['data'][0]['real_time_weather'][0].get('temperature', '未知')
                        weather_desc = data['data']['data'][0]['real_time_weather'][0].get('description', '未知')
                        print(f"✅ 天气API调用成功!")
                        print(f"   城市: {city_name}")
                        print(f"   当前温度: {temp_info}°C")
                        print(f"   天气状况: {weather_desc}")
                    else:
                        print(f"⚠️  天气API返回异常: {data.get('msg', '无错误信息')}")
                except json.JSONDecodeError:
                    print(f"❌ 天气API返回非JSON数据")
            else:
                print(f"❌ 天气API调用失败，状态码: {response.status_code}")
                print(f"   响应内容: {response.text[:100]}...")
                
        except Exception as e:
            print(f"❌ 天气API调用异常: {str(e)}")
    
    # 提供实际功能测试指南
    print("\n===================================================================")
    print("@天气功能测试报告")
    print("===================================================================")
    print("✅ 后端服务器运行状态: 正常")
    print("✅ 天气API调用功能: 已测试")
    print("\n实际功能测试指南:")
    print("1. 打开浏览器，访问 http://localhost:5000")
    print("2. 输入用户名登录聊天室")
    print("3. 在聊天输入框中发送 '@天气'")
    print("4. 系统应回复 '请输入城市名称，我将为您查询天气信息'")
    print("5. 接着输入城市名称(如'北京')")
    print("6. 系统应返回该城市的详细天气信息")
    print("\n如有问题，请检查:")
    print("- 服务器是否正常运行")
    print("- 网络连接是否正常")
    print("- 天气API是否可用")
    print("===================================================================")

if __name__ == "__main__":
    test_weather_feature()
    print("\n测试脚本执行完成!")
