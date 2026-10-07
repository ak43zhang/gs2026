# 代码安全基线检查清单

## 密钥与敏感信息

- [ ] **无明文密钥**：`settings.yaml`、`config.yaml`、`.env` 中无硬编码 API key / 数据库密码
- [ ] **.env 在 .gitignore**：环境变量文件不会被提交到 Git
- [ ] **Git 历史无密钥**：用 `git log -p | grep -i "api_key\|password\|secret\|token"` 检查历史
- [ ] **密钥轮换**：如果 Git 历史中已提交过密钥，立即轮换（撤销旧 key，生成新 key）
- [ ] **无密码打印**：代码中无 `print(password)` / `logger.info(api_key)` 等

## 输入验证

- [ ] **SQL 无拼接**：无 `f"SELECT * FROM t WHERE id={user_input}"`，全部用参数化查询
- [ ] **URL 无拼接**：用户输入不直接拼入 URL（防止 SSRF）
- [ ] **文件路径无拼接**：用户提供的文件名经过 `os.path.basename()` 清洗

## 依赖安全

- [ ] **requirements.txt 无未约束版本**：`package==1.0.0` 而非 `package>=1.0`
- [ ] **定期更新依赖**：`pip list --outdated` 检查已知漏洞
- [ ] **无废弃模块**：`md5` / `sha1` 等弱加密算法已替换

## 错误处理

- [ ] **无裸 `except:`**：全部改为 `except Exception:` 或更具体的异常
- [ ] **无 `sys.exit()` / `os._exit()`**：库代码中禁止硬退出
- [ ] **错误信息不泄露敏感信息**：异常返回中无堆栈详情 / 数据库结构 / 内部路径

## 权限与访问

- [ ] **无硬编码管理员权限**：不自动以 root/admin 运行
- [ ] **数据库账号最小权限**：应用账号无 DROP/ALTER 权限（仅 SELECT/INSERT/UPDATE）
- [ ] **无本地调试后门**：如 `if __name__ == '__main__': import pdb; pdb.set_trace()`

## 网络与外部请求

- [ ] **外部请求有超时**：无无限等待的 `requests.get(url)`（需加 `timeout=10`）
- [ ] **有重试和退避**：外部 API 调用有指数退避重试
- [ ] **无请求凭据泄露**：Authorization header / cookie 不写入日志
