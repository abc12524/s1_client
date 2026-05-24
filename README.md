# S1 Forum API Client

Python 客户端库和命令行工具，用于浏览 [Stage1st (saraba1st.com)](https://stage1st.com/2b) Discuz! 论坛。

## 安装

```bash
git clone https://github.com/<你的用户名>/s1-client.git
cd s1-client
pip install -r requirements.txt  # 若需要生成
```

或直接使用：

```bash
python -m s1_client --help
```

## 使用

### 命令行

```bash
# 列出版块
python -m s1_client forums

# 列出某版块的帖子
python -m s1_client threads <fid>
python -m s1_client threads <fid> --page 2

# 查看帖子内容
python -m s1_client posts <tid>
python -m s1_client posts <tid> --last 3     # 最后3页

# 浏览时显示评分
python -m s1_client posts <tid> --rate

# 登录（用于回复）
python -m s1_client login <用户名> <密码>

# 回复帖子（需先登录）
python -m s1_client reply <tid> "回复内容"

# 自然语言查询（供AI使用）
python -m s1_client query "list forums"
python -m s1_client query "threads in forum 4"
python -m s1_client query "view thread 1234567"

# JSON 输出（便于程序处理）
python -m s1_client forums --json
python -m s1_client threads <fid> --json
python -m s1_client posts <tid> --json
```

### 作为 Python 包使用

```python
from s1_client import S1Client

client = S1Client()

# 获取版块列表
categories = client.get_forum_groups()
for cat in categories:
    print(cat.name)
    for forum in cat.forums:
        print(f"  [{forum.fid}] {forum.name}")

# 获取帖子列表
threads, page_info, types = client.get_threads(fid="4")
for t in threads:
    print(f"#{t.tid} {t.title} ({t.replies} replies)")

# 获取帖子内容
posts, page_info, thread = client.get_posts(tid="1234567")
for p in posts:
    print(f"#{p.number} {p.author}: {p.message[:100]}")

# 获取评分
rates = client.get_rates(tid="1234567", pid="12345")
for r in rates:
    print(f"  [{r.score:+d}] {r.user} - {r.reason}")

# 登录（可选，仅回复需要）
client.login("username", "password")

# 回复帖子
client.reply("1234567", "回复内容")
```

## 功能

- 浏览版块分类和版块列表
- 查看版块内帖子（支持分页、类型筛选）
- 查看帖子内容（支持分页、多页合并）
- 查看评分记录
- 登录和回复
- 自然语言查询接口
- JSON 输出模式
- 请求频率限制，防止触发风控

## 注意事项

- 该工具仅供学习研究使用
- 请求频率默认间隔 2 秒，避免触发论坛反爬机制
- Cookie 持久化在 `~/.s1_cookies.json`
- 回复功能需要先登录
