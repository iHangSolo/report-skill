# -*- coding: utf-8 -*-
from bs4 import BeautifulSoup
import re

with open('D:/users/Desktop/消息推送配置说明 - 文档 - 企业微信开发者中心.html', 'r', encoding='utf-8') as f:
    content = f.read()

soup = BeautifulSoup(content, 'html.parser')

# 提取所有代码块
code_blocks = soup.find_all('code', class_='language-javascript')

output = []
for code in code_blocks:
    text = code.get_text(strip=True)
    if 'msgtype' in text:
        output.append(text)

# 写入文件
with open('E:/date_agent/docs/wechat_webhook_api.md', 'w', encoding='utf-8') as f:
    f.write('# 企业微信机器人Webhook消息类型\n\n')
    f.write('## 支持的消息类型\n\n')
    f.write('- text: 文本类型\n')
    f.write('- markdown: Markdown类型\n')
    f.write('- markdown_v2: Markdown V2类型\n')
    f.write('- image: 图片类型\n')
    f.write('- news: 图文类型\n')
    f.write('- file: 文件类型\n')
    f.write('- voice: 语音类型\n')
    f.write('- template_card: 模板卡片类型\n\n')
    f.write('## 消息格式示例\n\n')
    for i, block in enumerate(output):
        f.write('### 示例 ' + str(i+1) + '\n\n```json\n' + block + '\n```\n\n')

print('提取完成，共' + str(len(output)) + '个示例')