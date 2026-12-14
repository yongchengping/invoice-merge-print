# 更新机制 / Update feed

## Microsoft Store 版本

通过 Microsoft Store 分发的 MSIX 版本由 **Store 自动更新**：

- 在 Partner Center 提交新版本（递增 `Package.appxmanifest` 的 `Version`）；
- 用户设备由 Store 自动下载/更新；
- 应用内「关于 → 检查更新」会打开 Store 的更新页面。

Store 版本不需要配置下面的自定义更新源。

## 独立 exe 版本（可选）

独立版支持一个静态 JSON 更新源，适合 GitHub Pages、公司静态服务器或对象存储。

### 1. 配置更新源

编辑 [updates.py](../updates.py)：

```python
UPDATE_FEED_URL = "https://your-name.github.io/invoice-print/latest.json"
```

也可以用环境变量临时覆盖（便于测试）：

```bat
set INVOICE_PRINT_UPDATE_URL=https://your-name.github.io/invoice-print/latest.json
```

> 默认值为空，应用不会联网。配置后，应用仅在启动时或用户点击「关于 → 检查更新」时请求该 JSON，不上传发票或个人信息。

### 2. 托管 latest.json

参考 [store/latest.example.json](../store/latest.example.json)：

```json
{
  "version": "1.0.1",
  "url": "https://your-name.github.io/invoice-print/downloads/InvoiceMergePrint-1.0.1.exe",
  "sha256": "可选，exe 的 SHA256",
  "mandatory": false,
  "notes": "本次更新说明"
}
```

要求：

- 使用 HTTPS；
- `version` 必须大于当前 `app.py` 中的 `APP_VERSION`；
- `url` 指向新的 exe 安装包（或下载页）；
- `notes` 会显示在更新提示中；
- 更新源只返回版本信息，不包含用户数据。

### 3. 发布新版本

1. 修改 `app.py` 中的 `APP_VERSION`（例如 `1.1.0`）；
2. 重新运行 `构建EXE.bat`；
3. 把新 exe 上传到发布地址；
4. 更新 `latest.json` 的 `version`、`url`、`notes`；
5. 用户下次启动应用时会收到提示，也可以手动「关于 → 检查更新」；
6. 点击“是”会打开下载页，用户下载后替换旧 exe 即可。

### 4. 更强的自动更新（可选，后续可加）

当前实现是“检查 + 打开下载页”，不会静默替换正在运行的程序，避免误更新和权限问题。如果以后要做完全自动更新，建议：

- 使用 HTTPS + SHA256 校验；
- 下载到临时目录，校验签名/哈希；
- 由一个独立的小更新器在应用退出后替换 exe；
- 失败时保留旧版本并提示用户；
- 或者直接依赖 Microsoft Store 自动更新。

### 5. 安全建议

- 只使用 HTTPS；
- 更新源域名固定，不要接受重定向到未知域名；
- 独立 exe 建议使用 Azure Artifact Signing 或 OV 代码签名证书；
- Store 版本由 Microsoft Store 签名，不需要自备证书。
