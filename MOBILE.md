# CampusMatch 手机安装和发版

- [统一安装页](https://campusmatch.com.cn/install) · [安卓正式包](https://github.com/oyj123321/campus-match/releases/latest/download/CampusMatch.apk) · [历史版本](https://github.com/oyj123321/campus-match/releases)
- [服务器更新与迁移](docs/server-update.md)。网站与安卓发版相互独立。本次无需数据库迁移。
- Android 7.0+，系统 WebView 联网加载官网。正式包名 cn.com.campusmatch.app，原内测包 cn.com.campusmatch.mobile 可共存。首次打开需登录。只声明网络权限，不提供原生推送。
- 正式签名证书 SHA-256 为 7fb60ecfa10d05c807c9aaf9e2f942e22579c94086807eee9a06d3dd4dd868fa。请在项目外离线备份正式签名库，密码分开保管，勿提交到仓库。

## 网站

部署时保留 HTTPS 根路径 /sw.js，返回 JavaScript。/static/brand/site.webmanifest 应以 application/manifest+json 提供。仅缓存离线页。安卓下载走 /download/android 跳转到 GitHub 最新正式版本的 CampusMatch.apk。每次标记为 latest 的版本须保留同名资产。海外网络不畅时可使用浏览器安装方式。使用 requirements.txt、playwright 和 Chromium 运行 python tests/mobile_smoke.py 复测安装流程。

## 安卓发布

1. 更新 android/AndroidManifest.xml 的 versionName，递增 versionCode，更新 android/release-notes.md 与 CHANGELOG.md，提交到 feature/mobile-install 分支。新标签必须与 versionName 一致。不要重复使用或强推已有标签。
2. 创建并推送标签，如 git tag android-v1.0.1 和 git push origin android-v1.0.1。发布流程使用 Android SDK Platform 35、Build Tools 35.0.0、JDK 17、Python 3 和 GitHub CLI。
3. 本机发布时将 JAVA_HOME、ANDROID_HOME、CM_KEYSTORE 和 CM_STORE_PASS 指向受信任的正式构建环境。在干净的标签提交运行 python android/release.py --publish。脚本编译、签名、验签并上传 APK 和 SHA-256。省略 --publish 仅本地构建。单别名 PKCS12 的密钥密码应与库密码一致。
4. 本仓库已启用云端发布，仅在受限制的 android-production 环境配置 CM_RELEASE_P12（正式库 Base64）和 CM_STORE_PASS，仅允许 android-v* 标签发布。不要同时在本机与云端发布同一标签。
5. 下载正式包，核对附件 SHA-256、证书、包名、版本和真机升级。网页更新无需重新打包。

验证云端签名时使用与版本对应的 android-v1.0.0-verify 形式标签，不创建 Release。先推送分支，再单独推送标签。
