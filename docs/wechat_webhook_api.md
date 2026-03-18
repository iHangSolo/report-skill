# 企业微信 - 消息推送配置说明

> 文档地址：https://developer.work.weixin.qq.com/document/path/99110
> 最后更新：2025/08/07

---

## 一、如何使用消息推送

### Webhook 地址
在创建消息推送页面、创建完成页面、消息推送详情页面可以看到 webhook 地址。

**示例：**
```
https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=693a91f6-7xxx-4bc4-97a0-0ec2sifa5aaa
```

⚠️ **注意：保护好 webhook 地址，避免泄漏！**

### 发送消息示例
```bash
curl 'https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=YOUR_KEY' \
  -H 'Content-Type: application/json' \
  -d '{
    "msgtype": "text",
    "text": {
      "content": "hello world"
    }
  }'
```

---

## 二、支持的消息类型

| 类型 | msgtype | 说明 |
|------|---------|------|
| 文本 | `text` | 最长 2048 字节 |
| Markdown | `markdown` | 最长 4096 字节 |
| Markdown V2 | `markdown_v2` | 最长 4096 字节，支持更多语法 |
| 图片 | `image` | Base64 编码，最大 2M，支持 JPG/PNG |
| 图文 | `news` | 1-8 条图文 |
| 文件 | `file` | 需要先上传获取 media_id |
| 语音 | `voice` | 需要先上传，最大 2M，不超过 60s，仅 AMR 格式 |
| 模版卡片 | `template_card` | 文本通知/图文展示 |

---

## 三、消息格式详解

### 1. 文本类型
```json
{
  "msgtype": "text",
  "text": {
    "content": "广州今日天气：29度",
    "mentioned_list": ["wangqing", "@all"],
    "mentioned_mobile_list": ["13800001111", "@all"]
  }
}
```

**参数说明：**
- `content`：文本内容，最长 2048 字节，UTF-8 编码
- `mentioned_list`：@ 成员的 userid 列表，`@all` 表示@所有人
- `mentioned_mobile_list`：@ 成员的手机号列表

---

### 2. Markdown 类型
```json
{
  "msgtype": "markdown",
  "markdown": {
    "content": "实时新增用户反馈<font color=\"warning\">132例</font>\n>类型:<font color=\"comment\">用户反馈</font>"
  }
}
```

**支持的 Markdown 语法：**
- 标题（1-6级）
- 加粗 `**bold**`
- 链接 `[文本](url)`
- 行内代码 `` `code` ``
- 引用 `> 引用文字`
- 字体颜色：
  - 绿色 `<font color="info">绿色</font>`
  - 灰色 `<font color="comment">灰色</font>`
  - 橙红色 `<font color="warning">橙红色</font>`

---

### 3. Markdown V2 类型
```json
{
  "msgtype": "markdown_v2",
  "markdown_v2": {
    "content": "# 标题\n**加粗**\n- 列表项\n| 表格 | 内容 |\n|-----|-----|\n| 值1 | 值2 |"
  }
}
```

**额外支持：**
- 斜体 `*斜体*`
- 有序/无序列表
- 图片 `![图片](url)`
- 分割线 `---`
- 代码块
- 表格

**不支持：** 字体颜色、@群成员语法

---

### 4. 图片类型
```json
{
  "msgtype": "image",
  "image": {
    "base64": "DATA",
    "md5": "MD5"
  }
}
```

**限制：** 图片最大 2M，支持 JPG/PNG 格式

---

### 5. 图文类型
```json
{
  "msgtype": "news",
  "news": {
    "articles": [
      {
        "title": "中秋节礼品领取",
        "description": "今年中秋节公司有豪礼相送",
        "url": "https://www.example.com",
        "picurl": "https://example.com/image.png"
      }
    ]
  }
}
```

**参数：**
- `title`：标题，不超过 128 字节
- `description`：描述，不超过 512 字节
- `url`：跳转链接
- `picurl`：图片链接，推荐尺寸：大图 1068×455，小图 150×150

---

### 6. 文件类型
```json
{
  "msgtype": "file",
  "file": {
    "media_id": "3a8asd892asd8asd"
  }
}
```

**文件限制：** 最大 20M

---

### 7. 语音类型
```json
{
  "msgtype": "voice",
  "voice": {
    "media_id": "MEDIA_ID"
  }
}
```

**限制：** 最大 2M，播放长度不超过 60s，仅支持 AMR 格式

---

### 8. 模版卡片类型

#### 文本通知模版卡片
```json
{
  "msgtype": "template_card",
  "template_card": {
    "card_type": "text_notice",
    "source": {
      "icon_url": "https://example.com/icon.png",
      "desc": "企业微信",
      "desc_color": 0
    },
    "main_title": {
      "title": "欢迎使用企业微信",
      "desc": "您的好友正在邀请您加入企业微信"
    },
    "emphasis_content": {
      "title": "100",
      "desc": "数据含义"
    },
    "sub_title_text": "下载企业微信还能抢红包！",
    "horizontal_content_list": [
      {
        "keyname": "邀请人",
        "value": "张三"
      },
      {
        "keyname": "企微官网",
        "value": "点击访问",
        "type": 1,
        "url": "https://work.weixin.qq.com"
      }
    ],
    "jump_list": [
      {
        "type": 1,
        "url": "https://work.weixin.qq.com",
        "title": "企业微信官网"
      }
    ],
    "card_action": {
      "type": 1,
      "url": "https://work.weixin.qq.com"
    }
  }
}
```

#### 图文展示模版卡片
```json
{
  "msgtype": "template_card",
  "template_card": {
    "card_type": "news_notice",
    "source": {
      "icon_url": "https://example.com/icon.png",
      "desc": "企业微信"
    },
    "main_title": {
      "title": "欢迎使用企业微信",
      "desc": "您的好友正在邀请您加入企业微信"
    },
    "card_image": {
      "url": "https://example.com/image.png",
      "aspect_ratio": 2.25
    },
    "jump_list": [...],
    "card_action": {...}
  }
}
```

---

## 四、频率限制

每个消息推送发送的消息不能超过 **20 条/分钟**。

---

## 五、文件上传接口

**请求方式：** POST (HTTPS)
**请求地址：**
```
https://qyapi.weixin.qq.com/cgi-bin/webhook/upload_media?key=KEY&type=TYPE
```

**参数：**
- `key`：webhook 地址中的 key
- `type`：文件类型，`file`（普通文件）或 `voice`（语音）

**请求示例：**
```bash
POST https://qyapi.weixin.qq.com/cgi-bin/webhook/upload_media?key=YOUR_KEY&type=file
Content-Type: multipart/form-data; boundary=-------------------------acebdf13572468

---------------------------acebdf13572468
Content-Disposition: form-data; name="media";filename="wework.txt"; filelength=6
Content-Type: application/octet-stream

mytext
---------------------------acebdf13572468--
```

**返回示例：**
```json
{
  "errcode": 0,
  "errmsg": "ok",
  "type": "file",
  "media_id": "1G6nrLmr5EC3MMb_-zK1dDdzmd0p7cNliYu9V5w7o8K0",
  "created_at": "1380000000"
}
```

**文件限制：**
- 普通文件：最大 20M
- 语音：最大 2M，不超过 60s，仅支持 AMR 格式
- 所有文件大小必须大于 5 字节

**注意：** `media_id` 仅 **3 天内有效**

---

## 六、返回值说明

```json
{
  "errcode": 0,
  "errmsg": "ok"
}
```

**常见错误码：**

| errcode | 说明 |
|---------|------|
| 0 | 成功 |
| 45009 | 接口调用超过限制 |
| 45046 | 网页应用账号不存在 |
| 40014 | 不合法的access_token |
| 40001 | 不合法的secret |
| 40003 | 不合法的UserID |
| 40013 | 不合法的CorpID |

---

## 七、常用代码片段

### Python 发送文本消息
```python
import requests

webhook_url = "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=YOUR_KEY"

data = {
    "msgtype": "text",
    "text": {
        "content": "这是测试消息",
        "mentioned_list": ["@all"]
    }
}

response = requests.post(webhook_url, json=data)
print(response.json())
```

### Python 发送 Markdown 消息
```python
import requests

webhook_url = "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=YOUR_KEY"

data = {
    "msgtype": "markdown",
    "markdown": {
        "content": "## 每日报告\n**新增用户**: <font color=\"warning\">100</font>\n> 来源: API"
    }
}

response = requests.post(webhook_url, json=data)
print(response.json())
```

### Python 发送图片消息
```python
import requests
import base64
import hashlib

webhook_url = "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=YOUR_KEY"

# 读取图片并编码
with open("image.png", "rb") as f:
    image_data = f.read()
    base64_data = base64.b64encode(image_data).decode()
    md5_data = hashlib.md5(image_data).hexdigest()

data = {
    "msgtype": "image",
    "image": {
        "base64": base64_data,
        "md5": md5_data
    }
}

response = requests.post(webhook_url, json=data)
print(response.json())
```

### Python 上传文件
```python
import requests

webhook_key = "YOUR_KEY"
upload_url = f"https://qyapi.weixin.qq.com/cgi-bin/webhook/upload_media?key={webhook_key}&type=file"

with open("report.csv", "rb") as f:
    files = {"media": ("report.csv", f)}
    response = requests.post(upload_url, files=files)
    result = response.json()
    if result["errcode"] == 0:
        media_id = result["media_id"]
        print(f"上传成功，media_id: {media_id}")
```