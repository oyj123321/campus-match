/* 找搭子分享卡：公开信息 + 这一局的二维码。不含学号和学校邮箱。 */
(function () {
    'use strict';

    function t(key) {
        return (typeof window.t === 'function') ? window.t(key) : key;
    }

    function isDevOrIpOrigin(url) {
        var s = String(url || '');
        if (!s || /localhost|127\.0\.0\.1/i.test(s)) return true;
        try {
            var host = String(new URL(s).hostname || '');
            if (/^\d{1,3}(?:\.\d{1,3}){3}$/.test(host)) return true;
        } catch (e) {
            return true;
        }
        return false;
    }

    function planUrl(path) {
        var base = String(window.CM_PUBLIC_URL || '').trim()
            || ((typeof location !== 'undefined' && location.origin) ? location.origin : '');
        if (isDevOrIpOrigin(base)) base = 'https://campusmatch.com.cn';
        return base.replace(/\/$/, '') + path;
    }

    function qrDataUrl(targetUrl) {
        if (typeof qrcode !== 'function') return '';
        var qr = qrcode(0, 'M');
        qr.addData(targetUrl);
        qr.make();
        var cell = 4;
        var count = qr.getModuleCount();
        var canvas = document.createElement('canvas');
        canvas.width = count * cell;
        canvas.height = count * cell;
        var ctx = canvas.getContext('2d');
        ctx.fillStyle = '#fffdf8';
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.fillStyle = '#141413';
        for (var r = 0; r < count; r++) {
            for (var c = 0; c < count; c++) {
                if (qr.isDark(r, c)) ctx.fillRect(c * cell, r * cell, cell, cell);
            }
        }
        return canvas.toDataURL('image/png');
    }

    function line(label, value) {
        if (!value) return '';
        var row = document.createElement('p');
        row.style.margin = '0 0 6px';
        row.style.fontSize = '14px';
        row.style.lineHeight = '1.5';
        row.style.color = '#3c3832';
        row.textContent = label ? (label + '  ' + value) : value;
        return row;
    }

    function buildCard(data, url) {
        var stage = document.createElement('div');
        stage.style.cssText = 'position:fixed;left:-4000px;top:0;width:360px;background:#f4eee3;color:#141413;font-family:"Segoe UI","Microsoft YaHei",sans-serif;';
        var card = document.createElement('div');
        card.style.cssText = 'padding:28px 26px 22px;';
        var brand = document.createElement('p');
        brand.style.cssText = 'margin:0 0 14px;font-size:12px;letter-spacing:.14em;color:#8a5a2b;';
        brand.textContent = 'CampusMatch  ·  ' + t('cm.shareBrand');
        var title = document.createElement('h2');
        title.style.cssText = 'margin:0 0 8px;font-size:26px;line-height:1.35;font-weight:700;';
        title.textContent = data.title || '';
        var cat = document.createElement('p');
        cat.style.cssText = 'margin:0 0 16px;font-size:13px;color:#8a5a2b;';
        cat.textContent = data.category || '';
        card.append(brand, title, cat);
        [line('', data.when), line('', data.place), line('', data.who), line('', data.fee),
            line('', (data.seats || '') + ' ' + t('cm.people'))].forEach(function (row) {
            if (row) card.append(row);
        });
        var host = document.createElement('p');
        host.style.cssText = 'margin:14px 0 0;font-size:14px;color:#141413;';
        host.textContent = [data.host, data.school].filter(Boolean).join(' · ');
        card.append(host);
        var foot = document.createElement('div');
        foot.style.cssText = 'display:flex;align-items:center;gap:14px;margin-top:22px;padding-top:16px;border-top:1px solid rgba(20,20,19,.12);';
        var cta = document.createElement('p');
        cta.style.cssText = 'margin:0;flex:1;font-size:15px;font-weight:650;line-height:1.45;';
        cta.textContent = t('cm.shareCta');
        var img = document.createElement('img');
        img.alt = '';
        img.width = 96;
        img.height = 96;
        img.src = qrDataUrl(url);
        img.style.cssText = 'width:96px;height:96px;background:#fffdf8;';
        foot.append(cta, img);
        card.append(foot);
        stage.append(card);
        document.body.append(stage);
        return stage;
    }

    function showPreview(dataUrl) {
        var old = document.getElementById('cm-share-preview');
        if (old) old.remove();
        var root = document.createElement('div');
        root.id = 'cm-share-preview';
        root.style.cssText = 'position:fixed;inset:0;z-index:80;background:rgba(20,20,19,.55);display:flex;align-items:center;justify-content:center;padding:20px;';
        var panel = document.createElement('div');
        panel.style.cssText = 'background:#f4eee3;color:#141413;border-radius:16px;padding:18px;max-width:420px;width:100%;';
        var heading = document.createElement('h3');
        heading.style.margin = '0 0 8px';
        heading.textContent = t('cm.shareReady');
        var hint = document.createElement('p');
        hint.style.cssText = 'margin:0 0 12px;color:#5c5850;font-size:13px;line-height:1.6;';
        hint.textContent = t('cm.shareHint');
        var image = document.createElement('img');
        image.src = dataUrl;
        image.alt = t('cm.share');
        image.style.cssText = 'width:100%;height:auto;border-radius:12px;';
        var save = document.createElement('a');
        save.href = dataUrl;
        save.download = 'campusmatch-plan.png';
        save.textContent = t('cm.shareSave');
        save.style.cssText = 'display:inline-block;margin-top:12px;padding:9px 15px;background:#141413;color:#f4eee3;border-radius:8px;text-decoration:none;';
        var close = document.createElement('button');
        close.type = 'button';
        close.textContent = '关闭';
        close.style.cssText = 'margin:12px 0 0 8px;padding:9px 15px;border:1px solid rgba(20,20,19,.18);background:transparent;border-radius:8px;';
        close.addEventListener('click', function () { root.remove(); });
        root.addEventListener('click', function (event) { if (event.target === root) root.remove(); });
        panel.append(heading, hint, image, save, close);
        root.append(panel);
        document.body.append(root);
    }

    document.addEventListener('DOMContentLoaded', function () {
        var button = document.getElementById('cm-share');
        var node = document.getElementById('cm-share-data');
        if (!button || !node || typeof html2canvas !== 'function') return;
        var data = JSON.parse(node.textContent);
        button.addEventListener('click', async function () {
            var url = planUrl(data.path || '/community');
            var stage = buildCard(data, url);
            try {
                var canvas = await html2canvas(stage, { backgroundColor: '#f4eee3', scale: 2 });
                showPreview(canvas.toDataURL('image/png'));
            } catch (e) {
                window.alert(t('cm.shareFail'));
            } finally {
                stage.remove();
            }
        });
    });
}());
