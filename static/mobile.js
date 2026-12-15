(() => {
  const native = navigator.userAgent.includes('CampusMatchAndroid/');
  const standalone = matchMedia('(display-mode: standalone)').matches || navigator.standalone;
  if ((native || standalone) && document.querySelector('#cm-install-link'))
    document.querySelector('#cm-install-link').hidden = true;
  if (!native && 'serviceWorker' in navigator && isSecureContext)
    navigator.serviceWorker.register('/sw.js').catch(err => console.warn('CampusMatch offline', err));
  const btn = document.querySelector('#cm-prompt');
  if (!btn) return;
  const status = document.querySelector('#cm-status');
  const ios = /iPhone|iPad|iPod/.test(navigator.userAgent) ||
    (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  if (native || standalone) {
    status.textContent = '已在应用中打开。';
    document.querySelector('#cm-steps').hidden = true;
    return;
  }
  document.querySelector('#cm-android').hidden = ios;
  document.querySelector(ios ? '#cm-ios' : '#cm-browser').open = true;
  if (/MicroMessenger|QQ\//i.test(navigator.userAgent))
    status.textContent = '请先从右上角菜单选择在系统浏览器中打开。';
  let prompt;
  window.addEventListener('beforeinstallprompt', e => {
    e.preventDefault(); prompt = e; btn.hidden = false;
  });
  btn.onclick = async () => {
    if (!prompt) return;
    const current = prompt; prompt = null; btn.hidden = true;
    await current.prompt();
  };
  window.addEventListener('appinstalled', () => {
    btn.hidden = true; status.textContent = '安装完成，可以从主屏幕打开了。';
  });
})();
