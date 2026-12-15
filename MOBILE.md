# CampusMatch 移动版 0.1.1

基于 cursor/roommate-match-e585 的 ddc9ecf。源码包包含完整项目和 mobile.patch。补丁仅用于相同基线，完整项目已含改动，不要重复应用。不要用这个副本直接覆盖线上数据或较新的代码。

## PWA
在现有项目中先用 git apply --check mobile.patch 检查，再用 git apply mobile.patch 合并。按现有方式部署 Flask 和静态资源，刷新 CDN。无需数据库迁移。HTTPS 根路径 /sw.js 必须转发给 Flask，返回 JavaScript，不能返回首页。/static/brand/site.webmanifest 应以 application/manifest+json 提供。访问 /install 检查安装步骤，首页页脚也有入口。只缓存断网提示，业务功能要联网。若需停用，保留 /sw.js 并发布注销 worker 的版本，不能只删除文件。

## 安卓
附件 APK 是独立的内部测试包，打开 https://campusmatch.com.cn/ ，不会启动本地测试站。Android 7.0+，包名 cn.com.campusmatch.mobile，依赖系统 WebView。仅声明网络权限。没有原生推送。发布前请用真机验证邮箱登录、返回、外链、图片保存与分享、组局和匹配。该包未做真机验证。
网站默认隐藏 APK 入口。如需对外发布，将正式签名包放入 static/downloads/CampusMatch.apk 并重新部署，服务器应提供 application/vnd.android.package-archive。不要把内部测试包直接当成正式版发布。
Windows 构建需要 JDK 17、Python 3、Android SDK Platform 35、Build Tools 35.0.0。设置 JAVA_HOME、ANDROID_HOME、CM_KEYSTORE 和 CM_STORE_PASS 后执行 python android/build.py。使用单别名且密钥和库密码一致的签名库。每次更新增加 versionCode，保留同一正式签名。测试签名保存在本机本次工作区 work/private-signing，不随源码分发。更换签名时同包名需先卸载测试版，会清除本地登录状态。不要将签名材料上传到 GitHub。
浏览器测试需安装 requirements.txt、playwright 和 Chromium，将测试 APK 复制至 static/downloads/CampusMatch.apk 后从项目根目录运行 python tests/mobile_smoke.py。测试使用内存数据库。
