# SSH Key 配置指南

## 📋 SSH Key 信息

### 公钥（添加到 GitCode）
```
ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIMRgZ1J3lQSbxd/CrgQMWfTfCLEdWEXADdaG04Qbms3r jackrane@gitcode
```

### 文件位置
- **私钥**：`~/.ssh/id_ed25519`
- **公钥**：`~/.ssh/id_ed25519.pub`
- **配置**：`~/.ssh/config`

---

## 🚀 完整操作步骤

### 1️⃣ 添加公钥到 GitCode

**访问**：https://gitcode.com/profile/keys

**操作**：
1. 点击 **添加SSH公钥**
2. 标题填写：`Jackrane-Server`
3. 公钥粘贴：
```
ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIMRgZ1J3lQSbxd/CrgQMWfTfCLEdWEXADdaG04Qbms3r jackrane@gitcode
```
4. 点击 **确定**

---

### 2️⃣ 修改远程仓库地址

```bash
cd /new-data/gxr/gxr/project/project

# 修改为 SSH 方式
git remote set-url origin git@gitcode.com:nuoyanxiaogege/zhikesuixing.git

# 验证
git remote -v
```

**期望输出**：
```
origin  git@gitcode.com:nuoyanxiaogege/zhikesuixing.git (fetch)
origin  git@gitcode.com:nuoyanxiaogege/zhikesuixing.git (push)
```

---

### 3️⃣ 测试 SSH 连接

```bash
ssh -T git@gitcode.com
```

**首次连接提示**：
```
The authenticity of host 'gitcode.com (xxx.xxx.xxx.xxx)' can't be established.
ED25519 key fingerprint is SHA256:xxx.
Are you sure you want to continue connecting (yes/no/[fingerprint])?
```

**输入**：`yes`

**成功输出**：
```
Welcome to GitCode, nuoyanxiaogege!
```

---

### 4️⃣ 推送代码

```bash
git push -u origin Jackrane
```

---

## 🔍 验证检查

### 检查 SSH Key 是否生效
```bash
# 查看已添加的 SSH Key
ssh-add -l

# 如果没有，手动添加
ssh-add ~/.ssh/id_ed25519
```

### 检查 Git 配置
```bash
git config user.name
git config user.email
git remote -v
git branch
```

---

## ⚠️ 常见问题

### 问题 1：Permission denied (publickey)

**原因**：公钥未添加到 GitCode 或私钥权限不对

**解决**：
```bash
# 检查权限
ls -la ~/.ssh/

# 修复权限
chmod 600 ~/.ssh/id_ed25519
chmod 644 ~/.ssh/id_ed25519.pub
chmod 600 ~/.ssh/config

# 重新添加公钥到 GitCode
cat ~/.ssh/id_ed25519.pub
```

---

### 问题 2：Could not resolve host

**原因**：网络问题或 DNS 解析失败

**解决**：
```bash
# 测试网络
ping gitcode.com

# 检查 DNS
nslookup gitcode.com

# 尝试使用 IP（临时方案）
# 在 /etc/hosts 中添加 GitCode 的 IP
```

---

### 问题 3：Host key verification failed

**原因**：GitCode 的 host key 变化

**解决**：
```bash
# 删除旧的 host key
ssh-keygen -R gitcode.com

# 重新连接
ssh -T git@gitcode.com
```

---

## 📊 SSH vs HTTPS 对比

| 特性 | SSH | HTTPS |
|------|-----|-------|
| **认证方式** | SSH Key | 用户名+密码/Token |
| **安全性** | 更高 | 较高 |
| **便利性** | 一次配置，免密码 | 每次都需要密码 |
| **适用场景** | 频繁推送 | 偶尔使用 |
| **配置复杂度** | 中等 | 简单 |

**推荐**：频繁推送使用 SSH，偶尔使用 HTTPS。

---

## 🎯 快速命令汇总

```bash
# 1. 修改远程地址
git remote set-url origin git@gitcode.com:nuoyanxiaogege/zhikesuixing.git

# 2. 测试连接
ssh -T git@gitcode.com

# 3. 推送代码
git push -u origin Jackrane

# 4. 查看远程分支
git branch -r

# 5. 查看提交历史
git log --oneline
```

---

## ✅ 成功标志

推送成功后，访问以下地址查看代码：
- **仓库主页**：https://gitcode.com/nuoyanxiaogege/zhikesuixing
- **Jackrane 分支**：https://gitcode.com/nuoyanxiaogege/zhikesuixing/tree/Jackrane

---

## 🔐 安全提醒

1. **私钥保密**：`~/.ssh/id_ed25519` 绝对不能分享
2. **权限设置**：私钥文件权限必须是 600
3. **定期轮换**：建议每 6-12 个月更换一次 SSH Key
4. **多设备管理**：每个设备使用独立的 SSH Key

---

**完成以上步骤后，你就可以通过 SSH 方式推送代码到 GitCode 了！** 🎉
