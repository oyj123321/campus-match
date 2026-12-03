/* 找搭子分享卡：公开信息 + 这一局的二维码。不含学号和学校邮箱。
   冰雪节开启时换成冰川蓝和鎏金；节日结束后仍是米白卡片。 */
(function () {
    'use strict';

    var PLAIN = {
        stage: '#f4eee3',
        card: '#f4eee3',
        ink: '#141413',
        sub: '#3c3832',
        gold: '#8a5a2b',
        line: 'rgba(20,20,19,.12)',
        qrPaper: '#fffdf8',
        qrInk: '#141413',
        veil: 'rgba(20,20,19,.55)',
        hint: '#5c5850',
        saveBg: '#141413',
        saveInk: '#f4eee3',
        closeBorder: 'rgba(20,20,19,.18)'
    };
    var SNOW = {
        stage: '#0e3a6e',
        card: '#f4fbff',
        ink: '#0f2b48',
        sub: '#35587a',
        gold: '#b45309',
        line: 'rgba(56,189,248,.45)',
        qrPaper: '#ffffff',
        qrInk: '#0f2b48',
        veil: 'rgba(14,42,92,.62)',
        hint: '#35587a',
        saveBg: '#e11d48',
        saveInk: '#fef9c3',
        closeBorder: 'rgba(14,58,110,.28)',
        band: '#123f78',
        badge: '#e11d48',
        badgeInk: '#fef9c3',
        badgeEdge: '#fde047'
    };

    function t(key) {
        var value = (typeof window.t === 'function') ? window.t(key) : key;
        return value && value !== key ? value : ({
            'cm.shareBrand': '找搭子',
            'cm.shareCta': '扫码加入这场局',
            'cm.people': '人',
            'cm.shareReady': '卡片已生成',
            'cm.shareHint': '保存图片后发到微信或群里。卡片上没有学号和学校邮箱。',
            'cm.shareSave': '保存图片',
            'cm.shareFail': '卡片没生成，请再试一次',
            'cm.shareFest': '欢乐冰雪节'
        }[key] || key);
    }

    function snowOn(data) {
        return !!((data && data.festival) || (document.body && document.body.classList.contains('fest-christmas')));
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

    function qrDataUrl(targetUrl, theme) {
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
        ctx.fillStyle = theme.qrPaper;
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.fillStyle = theme.qrInk;
        for (var r = 0; r < count; r++) {
            for (var c = 0; c < count; c++) {
                if (qr.isDark(r, c)) ctx.fillRect(c * cell, r * cell, cell, cell);
            }
        }
        return canvas.toDataURL('image/png');
    }

    function loadImage(src) {
        return new Promise(function (resolve) {
            var img = new Image();
            img.onload = function () { resolve(img); };
            img.onerror = function () { resolve(null); };
            img.src = src;
        });
    }

    function line(value, theme) {
        if (!value) return null;
        var row = document.createElement('p');
        row.style.margin = '0 0 6px';
        row.style.fontSize = '14px';
        row.style.lineHeight = '1.5';
        row.style.color = theme.sub;
        row.textContent = value;
        return row;
    }

    function buildCard(data, url, theme, snow) {
        var stage = document.createElement('div');
        stage.style.cssText = 'position:fixed;left:-4000px;top:0;width:360px;background:' + theme.stage + ';color:' + theme.ink + ';font-family:"Segoe UI","Microsoft YaHei",sans-serif;';
        var card = document.createElement('div');
        card.style.cssText = 'margin:' + (snow ? '12px' : '0') + ';background:' + theme.card + ';border-radius:' + (snow ? '18px' : '0') + ';overflow:hidden;';

        if (snow) {
            var band = document.createElement('div');
            band.style.cssText = 'display:flex;align-items:center;justify-content:space-between;gap:12px;padding:16px 18px 14px;background:' + theme.band + ';';
            var brandWrap = document.createElement('div');
            var brand = document.createElement('p');
            brand.style.cssText = 'margin:0 0 8px;font-size:12px;letter-spacing:.12em;color:#fde047;';
            brand.textContent = 'CampusMatch  ·  ' + t('cm.shareBrand');
            var badge = document.createElement('p');
            badge.style.cssText = 'display:inline-block;margin:0;padding:3px 10px 2px;border-radius:999px;background:' + theme.badge + ';color:' + theme.badgeInk + ';border:1.5px solid ' + theme.badgeEdge + ';font-size:12px;letter-spacing:.06em;';
            badge.textContent = t('cm.shareFest');
            brandWrap.append(brand, badge);
            var flake = document.createElement('img');
            flake.alt = '';
            flake.width = 52;
            flake.height = 52;
            flake.src = '/static/festival/christmas/3d-snowflake.png';
            flake.style.cssText = 'width:52px;height:52px;object-fit:contain;';
            band.append(brandWrap, flake);
            card.append(band);
        }

        var body = document.createElement('div');
        body.style.cssText = 'padding:' + (snow ? '18px 20px 8px' : '28px 26px 8px') + ';';
        if (!snow) {
            var plainBrand = document.createElement('p');
            plainBrand.style.cssText = 'margin:0 0 14px;font-size:12px;letter-spacing:.14em;color:' + theme.gold + ';';
            plainBrand.textContent = 'CampusMatch  ·  ' + t('cm.shareBrand');
            body.append(plainBrand);
        }
        var title = document.createElement('h2');
        title.style.cssText = 'margin:0 0 8px;font-size:26px;line-height:1.35;font-weight:700;color:' + theme.ink + ';';
        title.textContent = data.title || '';
        var cat = document.createElement('p');
        cat.style.cssText = 'margin:0 0 16px;font-size:13px;color:' + theme.gold + ';';
        cat.textContent = data.category || '';
        body.append(title, cat);
        [data.when, data.place, data.who, data.fee, (data.seats || '') + ' ' + t('cm.people')].forEach(function (value) {
            var row = line(value, theme);
            if (row) body.append(row);
        });
        var host = document.createElement('p');
        host.style.cssText = 'margin:14px 0 0;font-size:14px;color:' + theme.ink + ';';
        host.textContent = [data.host, data.school].filter(Boolean).join(' · ');
        body.append(host);
        card.append(body);

        var foot = document.createElement('div');
        foot.style.cssText = 'display:flex;align-items:center;gap:12px;margin:14px ' + (snow ? '18px' : '26px') + ' 18px;padding-top:14px;border-top:1px solid ' + theme.line + ';';
        if (snow) {
            var penguin = document.createElement('img');
            penguin.alt = '';
            penguin.width = 54;
            penguin.height = 54;
            penguin.src = '/static/festival/christmas/3d-penguin.png';
            penguin.style.cssText = 'width:54px;height:54px;object-fit:contain;flex:none;';
            foot.append(penguin);
        }
        var cta = document.createElement('p');
        cta.style.cssText = 'margin:0;flex:1;font-size:15px;font-weight:650;line-height:1.45;color:' + theme.ink + ';';
        cta.textContent = t('cm.shareCta');
        var img = document.createElement('img');
        img.alt = '';
        img.width = 96;
        img.height = 96;
        img.src = qrDataUrl(url, theme);
        img.style.cssText = 'width:96px;height:96px;background:' + theme.qrPaper + ';flex:none;';
        foot.append(cta, img);
        card.append(foot);
        stage.append(card);
        document.body.append(stage);
        return stage;
    }

    function showPreview(dataUrl, theme) {
        var old = document.getElementById('cm-share-preview');
        if (old) old.remove();
        var root = document.createElement('div');
        root.id = 'cm-share-preview';
        root.style.cssText = 'position:fixed;inset:0;z-index:80;background:' + theme.veil + ';display:flex;align-items:center;justify-content:center;padding:20px;';
        var panel = document.createElement('div');
        panel.style.cssText = 'background:' + theme.card + ';color:' + theme.ink + ';border-radius:16px;padding:18px;max-width:420px;width:100%;';
        var heading = document.createElement('h3');
        heading.style.margin = '0 0 8px';
        heading.textContent = t('cm.shareReady');
        var hint = document.createElement('p');
        hint.style.cssText = 'margin:0 0 12px;color:' + theme.hint + ';font-size:13px;line-height:1.6;';
        hint.textContent = t('cm.shareHint');
        var image = document.createElement('img');
        image.src = dataUrl;
        image.alt = t('cm.share');
        image.style.cssText = 'width:100%;height:auto;border-radius:12px;';
        var save = document.createElement('a');
        save.href = dataUrl;
        save.download = 'campusmatch-plan.png';
        save.textContent = t('cm.shareSave');
        save.style.cssText = 'display:inline-block;margin-top:12px;padding:9px 15px;background:' + theme.saveBg + ';color:' + theme.saveInk + ';border-radius:8px;text-decoration:none;';
        var close = document.createElement('button');
        close.type = 'button';
        close.textContent = '关闭';
        close.style.cssText = 'margin:12px 0 0 8px;padding:9px 15px;border:1px solid ' + theme.closeBorder + ';background:transparent;border-radius:8px;color:' + theme.ink + ';';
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
            var snow = snowOn(data);
            var theme = snow ? SNOW : PLAIN;
            var url = planUrl(data.path || '/community');
            if (snow) {
                await Promise.all([
                    loadImage('/static/festival/christmas/3d-snowflake.png'),
                    loadImage('/static/festival/christmas/3d-penguin.png')
                ]);
            }
            var stage = buildCard(data, url, theme, snow);
            try {
                var canvas = await html2canvas(stage, { backgroundColor: theme.stage, scale: 2, useCORS: true });
                showPreview(canvas.toDataURL('image/png'), theme);
            } catch (e) {
                window.alert(t('cm.shareFail'));
            } finally {
                stage.remove();
            }
        });
    });
}());
