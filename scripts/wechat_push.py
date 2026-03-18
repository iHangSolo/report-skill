# -*- coding: utf-8 -*-
import requests
import json

def load_config():
    """加载webhook配置"""
    with open('E:/date_agent/config/wechat_webhook.json', 'r', encoding='utf-8') as f:
        return json.load(f)

def send_text(content):
    """发送文本消息"""
    config = load_config()
    webhook_url = config['webhook_url']

    data = {
        "msgtype": "text",
        "text": {
            "content": content
        }
    }

    response = requests.post(webhook_url, json=data, headers={'Content-Type': 'application/json'})
    return response.json()

def send_markdown(content):
    """发送Markdown消息"""
    config = load_config()
    webhook_url = config['webhook_url']

    data = {
        "msgtype": "markdown",
        "markdown": {
            "content": content
        }
    }

    response = requests.post(webhook_url, json=data, headers={'Content-Type': 'application/json'})
    return response.json()

if __name__ == "__main__":
    # 测试发送
    result = send_text("测试推送：企业微信机器人webhook配置成功！")
    print(f"发送结果: {result}")