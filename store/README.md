# Microsoft Store packaging / 微软商店打包

This folder contains a starting point for a **Windows MSIX** submission. The desktop exe remains the application; MSIX supplies the Store identity, logos, and install/uninstall integration.

[中文上架步骤、商店截图与审核文案](微软商店提交指南.md)

## Build and submit

Open the existing MSIX product in Partner Center. Double-click `生成商店安装包.bat` in the project root. Enter the three values from Product management → Product identity, followed by the reserved app name and a four-part package version. The build uses the EXE in the project root. Rebuild it first if the source has changed.

The script writes `store/InvoiceMergePrint.msix` only after MakeAppx succeeds. The source manifest remains a template. Store distribution is signed by Microsoft. For local installation tests use a separate test environment and a development certificate. See the [Microsoft readiness checklist](https://learn.microsoft.com/en-us/windows/apps/publish/store-readiness-checklist).

## Command line

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\store\build_msix.ps1 -Interactive
```

For non-interactive builds, pass `-IdentityName`, `-Publisher`, `-PublisherDisplayName`, `-DisplayName` and optionally `-Version`. The script searches PATH, the x64 Windows SDK tools, and the local InvoicePrintAssistant BuildTools directory. Only the desktop executable, generated manifest and six package logos are staged. The manifest exposes the stable execution alias `InvoiceMergePrint.exe`; on the first successful launch of the Store build, the app creates one desktop shortcut for the current user and caches its icon under `%LOCALAPPDATA%\InvoicePrintAssistant`. Standalone builds never create shortcuts. MSIX has no install-time desktop-shortcut declaration, so the Start menu entry is available immediately and the desktop shortcut is created on first launch. `listings.json` contains the reviewed Store copy for nine languages.
