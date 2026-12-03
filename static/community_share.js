/* 找搭子分享卡：夜场海报。黑底、大标题、一块抽象图形、底角放时间和地点。
   不含学号和学校邮箱。冰雪节只在左上多一行字。 */
(function () {
    'use strict';

    var THEME = {
        stage: '#0c0c0f',
        card: '#111113',
        ink: '#f7f7f5',
        sub: 'rgba(247,247,245,.72)',
        muted: 'rgba(247,247,245,.55)',
        qrPaper: '#ffffff',
        qrInk: '#111113',
        veil: 'rgba(0,0,0,.72)',
        hint: 'rgba(247,247,245,.72)',
        saveBg: '#f7f7f5',
        saveInk: '#111113',
        closeBorder: 'rgba(247,247,245,.28)'
    };

    function t(key) {
        var value = (typeof window.t === 'function') ? window.t(key) : key;
        return value && value !== key ? value : ({
            'cm.shareBrand': '找搭子',
            'cm.shareCta': '扫码加入',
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
        ctx.fillStyle = THEME.qrPaper;
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.fillStyle = THEME.qrInk;
        for (var r = 0; r < count; r++) {
            for (var c = 0; c < count; c++) {
                if (qr.isDark(r, c)) ctx.fillRect(c * cell, r * cell, cell, cell);
            }
        }
        return canvas.toDataURL('image/png');
    }

    function titleSize(text) {
        var n = String(text || '').length;
        if (n <= 6) return '54px';
        if (n <= 12) return '38px';
        if (n <= 24) return '28px';
        return '22px';
    }

    function shape() {
        var svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        svg.setAttribute('viewBox', '0 0 360 300');
        svg.setAttribute('width', '360');
        svg.setAttribute('height', '300');
        svg.setAttribute('aria-hidden', 'true');
        svg.style.cssText = 'display:block;width:100%;height:250px;';
        svg.innerHTML =
            '<defs>'
            + '<linearGradient id="cm-a" x1="0" y1="0" x2="1" y2="1">'
            + '<stop offset="0" stop-color="#7af0ff"/><stop offset="1" stop-color="#2ad4c5"/>'
            + '</linearGradient>'
            + '<linearGradient id="cm-b" x1="1" y1="0" x2="0" y2="1">'
            + '<stop offset="0" stop-color="#ff4fd8"/><stop offset="1" stop-color="#7c4dff"/>'
            + '</linearGradient>'
            + '</defs>'
            + '<path fill="url(#cm-a)" d="M18 168C58 36 168 8 228 78c48 56 18 132-62 118-58-10-118 28-148-28z"/>'
            + '<path fill="url(#cm-b)" opacity=".92" d="M168 28c78-24 168 36 148 118-18 74-118 92-156 28-28-48-46-92 8-146z"/>';
        return svg;
    }

    function textEl(tag, css, value) {
        var node = document.createElement(tag);
        node.style.cssText = css;
        node.textContent = value || '';
        return node;
    }

    function buildCard(data, url, snow) {
        var stage = document.createElement('div');
        stage.style.cssText = 'position:fixed;left:-4000px;top:0;width:360px;background:' + THEME.stage + ';color:' + THEME.ink + ';font-family:"Segoe UI","Microsoft YaHei",sans-serif;';
        var card = document.createElement('div');
        card.style.cssText = 'position:relative;background:' + THEME.card + ';padding:26px 24px 22px;overflow:hidden;';

        var kicker = 'CAMPUSMATCH  ·  ' + t('cm.shareBrand');
        if (snow) kicker = t('cm.shareFest') + '  ·  ' + kicker;
        card.append(textEl('p', 'position:relative;z-index:2;margin:0 0 22px;font-size:11px;letter-spacing:.16em;color:' + THEME.sub + ';', kicker));

        var title = textEl('h2', 'position:relative;z-index:2;margin:0;font-size:' + titleSize(data.title) + ';line-height:1.02;font-weight:800;letter-spacing:-0.03em;word-break:break-word;', data.title);
        var cat = textEl('p', 'position:relative;z-index:2;margin:12px 0 0;font-size:14px;letter-spacing:.12em;color:' + THEME.sub + ';', data.category || '');
        card.append(title, cat);

        var art = document.createElement('div');
        art.style.cssText = 'position:relative;z-index:1;margin:-92px -24px -12px;';
        art.append(shape());
        card.append(art);

        var facts = document.createElement('div');
        facts.style.cssText = 'position:relative;z-index:2;display:flex;justify-content:space-between;align-items:flex-end;gap:16px;';
        var left = document.createElement('div');
        left.style.cssText = 'min-width:0;flex:1;';
        var corners = document.createElement('div');
        corners.style.cssText = 'display:flex;justify-content:space-between;align-items:flex-end;gap:12px;margin:0 0 16px;';
        corners.append(
            textEl('p', 'margin:0;font-size:22px;line-height:1.2;font-weight:700;word-break:break-word;', data.when || ''),
            textEl('p', 'margin:0;max-width:46%;text-align:right;font-size:18px;line-height:1.25;font-weight:700;word-break:break-word;', data.place || '')
        );
        card.append(corners);
        var extra = [data.fee, (data.seats || '') + ' ' + t('cm.people'), data.who].filter(Boolean).join('  ·  ');
        if (extra) left.append(textEl('p', 'margin:0;font-size:13px;color:' + THEME.sub + ';', extra));
        var host = [data.host, data.school].filter(Boolean).join('  ·  ');
        if (host) left.append(textEl('p', 'margin:8px 0 0;font-size:13px;color:' + THEME.muted + ';', host));
        var right = document.createElement('div');
        right.style.cssText = 'text-align:right;flex:none;';
        var qr = document.createElement('img');
        qr.alt = '';
        qr.width = 86;
        qr.height = 86;
        qr.src = qrDataUrl(url);
        qr.style.cssText = 'width:86px;height:86px;background:#fff;display:inline-block;';
        var scan = textEl('p', 'margin:6px 0 0;font-size:11px;letter-spacing:.14em;color:' + THEME.sub + ';', t('cm.shareCta'));
        right.append(qr, scan);
        facts.append(left, right);
        card.append(facts);
        stage.append(card);
        document.body.append(stage);
        return stage;
    }

    function showPreview(dataUrl) {
        var old = document.getElementById('cm-share-preview');
        if (old) old.remove();
        var root = document.createElement('div');
        root.id = 'cm-share-preview';
        root.style.cssText = 'position:fixed;inset:0;z-index:80;background:' + THEME.veil + ';display:flex;align-items:center;justify-content:center;padding:20px;';
        var panel = document.createElement('div');
        panel.style.cssText = 'background:#16161a;color:' + THEME.ink + ';border-radius:16px;padding:18px;max-width:420px;width:100%;';
        var heading = textEl('h3', 'margin:0 0 8px;font-size:18px;', t('cm.shareReady'));
        var hint = textEl('p', 'margin:0 0 12px;color:' + THEME.hint + ';font-size:13px;line-height:1.6;', t('cm.shareHint'));
        var image = document.createElement('img');
        image.src = dataUrl;
        image.alt = t('cm.share');
        image.style.cssText = 'width:100%;height:auto;border-radius:8px;';
        var save = document.createElement('a');
        save.href = dataUrl;
        save.download = 'campusmatch-plan.png';
        save.textContent = t('cm.shareSave');
        save.style.cssText = 'display:inline-block;margin-top:12px;padding:9px 15px;background:' + THEME.saveBg + ';color:' + THEME.saveInk + ';border-radius:8px;text-decoration:none;';
        var close = document.createElement('button');
        close.type = 'button';
        close.textContent = '关闭';
        close.style.cssText = 'margin:12px 0 0 8px;padding:9px 15px;border:1px solid ' + THEME.closeBorder + ';background:transparent;border-radius:8px;color:' + THEME.ink + ';';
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
            var stage = buildCard(data, planUrl(data.path || '/community'), snowOn(data));
            try {
                var canvas = await html2canvas(stage, { backgroundColor: THEME.stage, scale: 2, useCORS: true });
                showPreview(canvas.toDataURL('image/png'));
            } catch (e) {
                window.alert(t('cm.shareFail'));
            } finally {
                stage.remove();
            }
        });
    });
}());
