import requests

# 测试天气API
def test_weather_api():
    print("测试wttr.in天气API...")
    
    city = "成都"
    url = f"https://wttr.in/{city}?format=j1"
    
    try:
        response = requests.get(url, timeout=10)
        print(f"状态码: {response.status_code}")
        print(f"响应内容: {response.text}")
        
        if response.status_code == 200:
            data = response.json()
            print(f"解析后的JSON数据: {data}")
            
            current_condition = data.get('current_condition', [{}])[0]
            city_name = data.get('nearest_area', [{}])[0].get('areaName', [{}])[0].get('value', city)
            temperature = current_condition.get('temp_C', '--')
            weather_desc = current_condition.get('weatherDesc', [{}])[0].get('value', '--')
            humidity = current_condition.get('humidity', '--')
            wind_dir = current_condition.get('windDir16Point', '--')
            wind_speed = current_condition.get('windspeedKmph', '--')
            update_time = current_condition.get('observation_time', '--')
            
            print(f"\n天气信息:")
            print(f"城市: {city_name}")
            print(f"温度: {temperature}°C")
            print(f"天气状况: {weather_desc}")
            print(f"湿度: {humidity}%")
            print(f"风向: {wind_dir}")
            print(f"风力: {wind_speed} km/h")
            print(f"更新时间: {update_time}")
        
    except Exception as e:
        print(f"错误: {e}")

if __name__ == "__main__":
    test_weather_api()