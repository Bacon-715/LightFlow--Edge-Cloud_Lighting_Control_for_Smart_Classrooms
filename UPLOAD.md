# 将智光随行上传到 GitHub

以下过程适用于 Windows PowerShell。使用本地 `GitHub` 文件夹作为仓库根目录。GitHub 上的仓库名可以叫 `smartlight-classroom`，与本地文件夹名独立。

## 1. 新建远程仓库

1. 登录 GitHub，打开 [创建仓库](https://github.com/new)。
2. 选择个人账号或团队组织，填写仓库名。描述可用“ESP32-S3 与 YOLOv8n 教室分区照明原型”。
3. 按团队发布计划选择可见性。首次协作可以先选 **Private**。
4. 保持空仓库，创建时取消勾选 README，并将 .gitignore 与 License 留空。这个发布包已带 README 和 .gitignore。
5. 创建后，在 **Quick setup** 复制 **HTTPS** 地址，格式为 `https://github.com/用户名/smartlight-classroom.git`。

官方流程见 [GitHub 导入本地代码指南](https://docs.github.com/en/migrations/importing-source-code/using-the-command-line-to-import-source-code/adding-locally-hosted-code-to-github)。

## 2. 初始化本地仓库并提交

打开 PowerShell。工作目录若已是竞赛项目根目录，执行 `Set-Location -LiteralPath '.\GitHub'`。也可直接从资源管理器进入 `GitHub` 后打开终端。执行 `Get-Location`，确认当前目录里有 `README.md`、`firmware` 和 `pc`。

```powershell
git --version
git init -b main
git status --short
```

如果此前未设置 Git 作者信息，在此仓库范围内设置用户名和提交邮箱。希望邮箱保持私密时，可使用 GitHub **Settings → Emails** 显示的 `noreply` 提交邮箱。 [GitHub 提交邮箱说明](https://docs.github.com/en/account-and-profile/how-tos/email-preferences/setting-your-commit-email-address)

```powershell
git config user.name "你的名字或 GitHub 用户名"
git config user.email "你的提交邮箱"
```

```powershell
git add --all
git diff --cached --name-only
git diff --cached --check
```

提交清单应包含源码和 Markdown 等发布文件。原始竞赛材料、私人照片、模型权重、构建目录及凭据留在本地。之前的项目档案含旧 API 密钥，如果仍有效，先在 DeepSeek 平台撤销并轮换。团队确定源码许可后，可以另外提交对应的 `LICENSE` 文件。

```powershell
git commit -m "Initial release of SmartLight prototype"
```

## 3. 连接 GitHub 并首次推送

```powershell
$smartlightRemote = Read-Host '粘贴刚复制的 GitHub HTTPS 仓库地址'
git remote add origin $smartlightRemote
git remote -v
git push -u origin main
git status -sb
```

如果 Git Credential Manager 打开浏览器，登录对该仓库有写权限的 GitHub 账号并完成授权。Git 的 HTTPS 推送通过浏览器凭据管理或 GitHub 支持的令牌认证。DeepSeek 密钥仅用于运行项目。 [GitHub 认证说明](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/about-authentication-to-github)

刷新 GitHub 仓库主页，确认默认分支是 `main`、README 正常显示、`firmware/` 和 `pc/` 都能打开。可在右侧 **About** 填写描述和主题，例如 `esp32-s3`、`esp-idf`、`yolov8`、`smart-classroom`、`edge-ai`。

## 4. 后续更新

在本地 `GitHub` 目录里继续开发。每次提交完成后推送到同一个远程仓库。

```powershell
git status
git add --all
git diff --cached --name-only
```

核对待提交清单后执行提交和推送。

```powershell
git commit -m "Describe the change"
git push
```

多人协作时，可以建功能分支并在 GitHub 发 Pull Request。首次共享时，在仓库 **Settings → Collaborators** 邀请队友，按团队需要分配权限。

## 常见问题

| 提示 | 处理方式 |
| --- | --- |
| `git` 无法识别 | 安装 [Git for Windows](https://git-scm.com/download/win) 后重新打开 PowerShell。 |
| `Author identity unknown` | 执行第 2 步的 `git config` 命令，再提交。 |
| `remote origin already exists` | 用 `git remote -v` 查看现有地址。确认需更换后执行 `git remote set-url origin $smartlightRemote`。 |
| `Repository not found` 或 403 | 检查地址是否复制正确，以及当前登录账号是否能访问并写入该仓库。 |
| `src refspec main does not match any` | 用 `git status` 检查是否已提交，用 `git branch --show-current` 核对分支名称。 |
| `non-fast-forward` 或 `fetch first` | 远程已有提交。保留远程内容，先通过 `git fetch origin` 查看远程分支。若是误勾选模板文件而形成两个独立历史，可执行 `git merge origin/main --allow-unrelated-histories`，处理冲突并提交后再推送。 |
