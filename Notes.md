| 学员端 | http://127.0.0.1:5173/ 
| 管理端 | http://127.0.0.1:5174/admin/ 
| API 文档 | http://127.0.0.1:8000/api/docs 

重启电脑后，启动后台前端：
cd "/Users/frozenfiah/Desktop/ACER/Agent_Learning/ClaudeCode 2026-10-28/云枢智学"

| 终端 | 启动命令 | 启动后访问 |
| 终端 1：学员端 | `make portal` | 
http://127.0.0.1:5173/

| 终端 2：管理端 | `make admin` | 
http://127.0.0.1:5174/admin/
[应用学习路线的迁移 'make migrate']

| 终端 3：后端 | `make api` | 
http://127.0.0.1:8000/api/docs

成功启动：
Local: http://127.0.0.1:5174/admin/

- 创建管理员: make init-admin

- 管理员登陆：admin，12345678；

- 临时密码：显示1次，24h有效期；

# 1. 查看修改了哪些文件
git status

# 2. 暂存需要提交的修改
git add .

# 3. 提交到本地，并说明本次改动
git commit -m "本次修改说明"

# 4. 推送到 GitHub
git push origin main

# 5.提交到Github
command + shift + p
<Developer: Reload Window>

# 代码保存
- 暂存更改；
- 填写提交信息；
- [提交和推送]；

# 学员管理
开发数据库0006，新模块0007；
数据库备份->项目目录：
backend/.backups/before-student-0007-20261216-220553.sql

# 学员登陆
id: student password:12345678

# DeepSeek API KEY:
For YunShuZhiXue:
sk-a0a6da7c79d2445282378ba71b6cd5e9

