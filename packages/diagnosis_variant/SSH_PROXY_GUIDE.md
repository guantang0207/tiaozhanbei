# SSH 代理配置完整指南

## 🎯 快速配置

### 第一步：确认你的代理信息

你需要知道以下信息：

```
代理类型：HTTP / SOCKS5
代理地址：127.0.0.1（本地）或 代理服务器IP
代理端口：7890 / 1080 / 8080 等
认证信息：用户名/密码（可选）
```

**常见代理软件默认端口**：
- Clash: 7890 (HTTP/SOCKS5)
- V2Ray: 10808 (SOCKS5), 10809 (HTTP)
- Shadowsocks: 1080 (SOCKS5)
- SSR: 1080 (SOCKS5)

---

## 🔧 配置方法

### 方法 1：使用 nc (netcat) - 推荐 ✅

**已安装**：`/usr/bin/nc` (netcat-openbsd)

#### HTTP 代理配置

编辑 `~/.ssh/config`：

```ssh-config
Host gitcode.com
    HostName gitcode.com
    User git
    IdentityFile ~/.ssh/id_ed25519
    ProxyCommand nc -X connect -x 127.0.0.1:7890 %h %p
```

**参数说明**：
- `-X connect`：使用 HTTP CONNECT 方法
- `-x 127.0.0.1:7890`：代理地址和端口
- `%h %p`：目标主机和端口（自动替换）

#### SOCKS5 代理配置

```ssh-config
Host gitcode.com
    HostName gitcode.com
    User git
    IdentityFile ~/.ssh/id_ed25519
    ProxyCommand nc -X 5 -x 127.0.0.1:1080 %h %p
```

**参数说明**：
- `-X 5`：使用 SOCKS5 协议
- `-x 127.0.0.1:1080`：代理地址和端口

---

### 方法 2：使用 socat（功能更强）

**安装**：
```bash
sudo apt-get install socat
```

#### HTTP 代理

```ssh-config
Host gitcode.com
    HostName gitcode.com
    User git
    IdentityFile ~/.ssh/id_ed25519
    ProxyCommand socat - PROXY:127.0.0.1:%h:%p,proxyport=7890
```

#### SOCKS5 代理

```ssh-config
Host gitcode.com
    HostName gitcode.com
    User git
    IdentityFile ~/.ssh/id_ed25519
    ProxyCommand socat - SOCKS5:127.0.0.1:%h:%p,socksport=1080
```

---

### 方法 3：使用 ProxyChains（全局代理）

**安装**：
```bash
sudo apt-get install proxychains4
```

**配置** `/etc/proxychains.conf`：
```ini
[ProxyList]
# 选择你的代理类型
http    127.0.0.1    7890
# 或
socks5  127.0.0.1    1080
```

**使用**：
```bash
proxychains4 ssh -T git@gitcode.com
proxychains4 git push -u origin Jackrane
```

---

### 方法 4：使用 Git 配置（仅 Git 走代理）

**HTTP 代理**：
```bash
git config --global http.proxy http://127.0.0.1:7890
git config --global https.proxy http://127.0.0.1:7890
```

**SOCKS5 代理**：
```bash
git config --global http.proxy socks5://127.0.0.1:1080
git config --global https.proxy socks5://127.0.0.1:1080
```

**仅对 GitCode 使用代理**：
```bash
git config --global http.https://gitcode.com.proxy http://127.0.0.1:7890
```

**取消代理**：
```bash
git config --global --unset http.proxy
git config --global --unset https.proxy
```

---

## 📝 完整配置示例

### 示例 1：本地 Clash 代理（HTTP）

```ssh-config
# ~/.ssh/config
Host gitcode.com
    HostName gitcode.com
    User git
    IdentityFile ~/.ssh/id_ed25519
    IdentitiesOnly yes
    PreferredAuthentications publickey
    StrictHostKeyChecking no
    ProxyCommand nc -X connect -x 127.0.0.1:7890 %h %p
```

### 示例 2：本地 V2Ray 代理（SOCKS5）

```ssh-config
# ~/.ssh/config
Host gitcode.com
    HostName gitcode.com
    User git
    IdentityFile ~/.ssh/id_ed25519
    IdentitiesOnly yes
    PreferredAuthentications publickey
    StrictHostKeyChecking no
    ProxyCommand nc -X 5 -x 127.0.0.1:10808 %h %p
```

### 示例 3：远程代理服务器（需要认证）

```ssh-config
# ~/.ssh/config
Host gitcode.com
    HostName gitcode.com
    User git
    IdentityFile ~/.ssh/id_ed25519
    IdentitiesOnly yes
    PreferredAuthentications publickey
    StrictHostKeyChecking no
    ProxyCommand nc -X connect -x proxy.example.com:8080 -P username -A password %h %p
```

### 示例 4：多个 Git 平台使用不同代理

```ssh-config
# GitCode 使用代理 1
Host gitcode.com
    HostName gitcode.com
    User git
    IdentityFile ~/.ssh/id_ed25519
    ProxyCommand nc -X connect -x 127.0.0.1:7890 %h %p

# GitHub 使用代理 2
Host github.com
    HostName github.com
    User git
    IdentityFile ~/.ssh/id_github
    ProxyCommand nc -X connect -x 127.0.0.1:1080 %h %p

# Gitee 直连（不使用代理）
Host gitee.com
    HostName gitee.com
    User git
    IdentityFile ~/.ssh/id_gitee
```

---

## 🧪 测试配置

### 1. 测试 SSH 连接

```bash
# 详细输出，查看代理连接过程
ssh -T git@gitcode.com -v
```

**成功输出**：
```
debug1: Executing proxy command: exec nc -X connect -x 127.0.0.1:7890 gitcode.com 22
...
Welcome to GitCode, nuoyanxiaogege!
```

### 2. 测试 Git 推送

```bash
git push -u origin Jackrane
```

### 3. 检查代理是否生效

```bash
# 查看 SSH 配置
cat ~/.ssh/config

# 查看 Git 配置
git config --global --get-regexp proxy

# 查看网络连接
netstat -an | grep 7890  # 或你的代理端口
```

---

## ⚠️ 常见问题

### 问题 1：nc: invalid option -- 'X'

**原因**：nc 版本不支持 `-X` 参数

**解决**：安装 nmap 版本的 nc
```bash
sudo apt-get install nmap
# 或使用 ncat
ProxyCommand ncat --proxy 127.0.0.1:7890 --proxy-type http %h %p
```

---

### 问题 2：Connection refused

**原因**：代理服务器未启动或端口不对

**解决**：
```bash
# 检查代理是否运行
netstat -an | grep 7890

# 检查端口是否正确
# Clash: 7890
# V2Ray: 10808/10809
# Shadowsocks: 1080
```

---

### 问题 3：Proxy connection failed

**原因**：代理配置错误或代理服务器无法访问

**解决**：
```bash
# 手动测试代理
curl -x http://127.0.0.1:7890 https://gitcode.com

# 检查代理日志
# 查看 Clash/V2Ray 等软件的日志
```

---

### 问题 4：Permission denied (publickey)

**原因**：SSH key 未添加到 GitCode

**解决**：
```bash
# 查看公钥
cat ~/.ssh/id_ed25519.pub

# 复制到 GitCode
# https://gitcode.com/profile/keys
```

---

## 📊 代理方案对比

| 方案 | 优点 | 缺点 | 适用场景 |
|------|------|------|----------|
| **nc (netcat)** | 简单，系统自带 | 功能有限 | 本地代理 |
| **socat** | 功能强大，支持多种协议 | 需要安装 | 复杂场景 |
| **proxychains** | 全局代理，支持所有命令 | 需要 sudo | 全面代理 |
| **git config** | 仅 Git 走代理，简单 | 只对 Git 有效 | 仅 Git 需要代理 |

**推荐**：
- 本地代理 → **nc (netcat)**
- 仅 Git → **git config**
- 全局代理 → **proxychains**

---

## 🎯 快速上手

### 步骤 1：确认代理信息

```bash
# 查看代理是否运行
netstat -an | grep LISTEN | grep -E "7890|1080|10808"
```

### 步骤 2：配置 SSH

```bash
# 编辑配置
nano ~/.ssh/config

# 添加以下内容（HTTP 代理示例）
Host gitcode.com
    HostName gitcode.com
    User git
    IdentityFile ~/.ssh/id_ed25519
    ProxyCommand nc -X connect -x 127.0.0.1:7890 %h %p
```

### 步骤 3：测试连接

```bash
ssh -T git@gitcode.com
```

### 步骤 4：推送代码

```bash
git push -u origin Jackrane
```

---

## 🔍 调试技巧

### 1. 查看 SSH 详细日志

```bash
ssh -T git@gitcode.com -vvv
```

### 2. 测试代理连接

```bash
# HTTP 代理
curl -x http://127.0.0.1:7890 -I https://gitcode.com

# SOCKS5 代理
curl -x socks5://127.0.0.1:1080 -I https://gitcode.com
```

### 3. 检查端口占用

```bash
# 查看代理端口
sudo lsof -i :7890

# 查看 SSH 连接
sudo lsof -i :22
```

---

## 📚 参考资源

- [OpenSSH ProxyCommand 文档](https://man.openbsd.org/ssh_config#ProxyCommand)
- [nc 命令手册](https://man7.org/linux/man-pages/man1/nc.1.html)
- [Git SSH 配置](https://git-scm.com/book/en/v2/Git-on-the-Server-Generating-Your-SSH-Public-Key)

---

## ✅ 检查清单

- [ ] 确认代理服务器已启动
- [ ] 确认代理地址和端口正确
- [ ] 配置 `~/.ssh/config` 添加 ProxyCommand
- [ ] 设置正确的文件权限（600）
- [ ] 测试 SSH 连接（`ssh -T git@gitcode.com`）
- [ ] 推送代码（`git push -u origin Jackrane`）

---

**请告诉我你的代理类型和端口，我帮你完成配置！** 🎯
