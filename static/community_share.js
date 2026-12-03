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

    function bez(a, b, c, d, t) {
        var u = 1 - t;
        return u * u * u * a + 3 * u * u * t * b + 3 * u * t * t * c + t * t * t * d;
    }

    function chain(segments, steps) {
        var pts = [];
        segments.forEach(function (s, index) {
            for (var i = index ? 1 : 0; i <= steps; i++) {
                var t = i / steps;
                pts.push({
                    x: bez(s[0].x, s[1].x, s[2].x, s[3].x, t),
                    y: bez(s[0].y, s[1].y, s[2].y, s[3].y, t)
                });
            }
        });
        return pts;
    }

    function mix(a, b, t) {
        function part(hex) {
            return [parseInt(hex.slice(1, 3), 16), parseInt(hex.slice(3, 5), 16), parseInt(hex.slice(5, 7), 16)];
        }
        var from = part(a);
        var to = part(b);
        return 'rgb(' + from.map(function (v, i) {
            return Math.round(v + (to[i] - v) * t);
        }).join(',') + ')';
    }

    function ink(colors, t) {
        var stops = Array.isArray(colors) ? colors : [colors[0], colors[1]];
        var x = Math.max(0, Math.min(1, t)) * (stops.length - 1);
        var i = Math.min(stops.length - 2, Math.floor(x));
        return mix(stops[i], stops[i + 1], x - i);
    }

    function shifted(pts, amount, widthAt) {
        var out = [];
        for (var i = 0; i < pts.length; i++) {
            var prev = pts[Math.max(0, i - 1)];
            var next = pts[Math.min(pts.length - 1, i + 1)];
            var dx = next.x - prev.x;
            var dy = next.y - prev.y;
            var len = Math.hypot(dx, dy) || 1;
            var t = i / (pts.length - 1);
            var dist = amount * widthAt(t);
            out.push({ x: pts[i].x + (-dy / len) * dist, y: pts[i].y + (dx / len) * dist });
        }
        return out;
    }

    function trace(ctx, pts) {
        ctx.beginPath();
        ctx.moveTo(pts[0].x, pts[0].y);
        for (var i = 1; i < pts.length; i++) ctx.lineTo(pts[i].x, pts[i].y);
        ctx.stroke();
    }

    function sheet(ctx, segments, from, to, widthAt, alpha) {
        var spine = chain(segments, 42);
        var lines = 32;
        ctx.lineCap = 'butt';
        ctx.lineJoin = 'round';
        for (var k = 0; k < lines; k++) {
            var across = k / (lines - 1);
            var pts = shifted(spine, (across - 0.5) * 2, widthAt);
            for (var i = 1; i < pts.length; i++) {
                var t = (i - 0.5) / (pts.length - 1);
                ctx.strokeStyle = ink(from, t);
                ctx.globalAlpha = alpha * (0.55 + 0.45 * (1 - Math.abs(across - 0.5) * 1.4));
                ctx.lineWidth = 1.7;
                ctx.beginPath();
                ctx.moveTo(pts[i - 1].x, pts[i - 1].y);
                ctx.lineTo(pts[i].x, pts[i].y);
                ctx.stroke();
            }
        }
        ctx.lineWidth = 1;
        for (var n = 4; n < spine.length - 2; n += 3) {
            var t = n / (spine.length - 1);
            var left = shifted(spine, -1, widthAt)[n];
            var right = shifted(spine, 1, widthAt)[n];
            ctx.strokeStyle = ink(from, t);
            ctx.globalAlpha = alpha * 0.45;
            ctx.beginPath();
            ctx.moveTo(left.x, left.y);
            ctx.lineTo(right.x, right.y);
            ctx.stroke();
        }
        ctx.globalAlpha = 1;
    }

    function flake(ctx, x, y, radius, color) {
        ctx.save();
        ctx.translate(x, y);
        ctx.strokeStyle = color;
        ctx.lineWidth = 1.6;
        ctx.lineCap = 'round';
        for (var i = 0; i < 6; i++) {
            ctx.rotate(Math.PI / 3);
            ctx.beginPath();
            ctx.moveTo(0, 0);
            ctx.lineTo(0, -radius);
            ctx.moveTo(0, -radius * 0.48);
            ctx.lineTo(radius * 0.22, -radius * 0.68);
            ctx.moveTo(0, -radius * 0.48);
            ctx.lineTo(-radius * 0.22, -radius * 0.68);
            ctx.stroke();
        }
        ctx.restore();
    }

    function shape(snow) {
        var canvas = document.createElement('canvas');
        canvas.width = 720;
        canvas.height = 340;
        var ctx = canvas.getContext('2d');
        var p = function (x, y) { return { x: x, y: y }; };
        var swell = function (t) { return 36 + 78 * Math.sin(Math.max(0, Math.min(1, t)) * Math.PI); };
        var twist = function (t) { return Math.cos((t - 0.08) * Math.PI * 1.35) * 92; };
        sheet(ctx, [
            [p(-40, 210), p(80, 300), p(240, 40), p(400, 190)],
            [p(400, 190), p(560, 340), p(640, 80), p(800, 160)]
        ], ['#06343c', '#3a1048'], null, swell, 0.4);
        sheet(ctx, [
            [p(-60, 70), p(70, 210), p(220, 20), p(360, 150)],
            [p(360, 150), p(500, 280), p(600, 20), p(790, 150)]
        ], ['#2cf3ea', '#ff2eb8', '#7a2bff'], null, twist, 1);
        if (snow) {
            ctx.globalAlpha = 0.85;
            flake(ctx, 36, 168, 16, '#e8fbff');
            flake(ctx, 668, 58, 18, '#f4f7ff');
            ctx.globalAlpha = 1;
        }
        var img = document.createElement('img');
        img.alt = '';
        img.src = canvas.toDataURL('image/png');
        img.style.cssText = 'display:block;width:100%;height:auto;';
        return img;
    }

    function textEl(tag, css, value) {
        var node = document.createElement(tag);
        node.style.cssText = css;
        node.textContent = value || '';
        return node;
    }

    function buildCard(data, url, snow) {
        var stage = document.createElement('div');
        stage.style.cssText = 'position:fixed;left:-4000px;top:0;width:360px;background:#050505;color:' + THEME.ink + ';font-family:"Segoe UI","Microsoft YaHei",sans-serif;';
        var card = document.createElement('div');
        card.style.cssText = 'position:relative;background:#050505;padding:26px 24px 22px;overflow:hidden;';
        var wash = document.createElement('canvas');
        wash.width = 8;
        wash.height = 640;
        var washCtx = wash.getContext('2d');
        var washInk = washCtx.createLinearGradient(0, 0, 0, 640);
        washInk.addColorStop(0, '#12325c');
        washInk.addColorStop(0.42, '#0a1830');
        washInk.addColorStop(1, '#050505');
        washCtx.fillStyle = washInk;
        washCtx.fillRect(0, 0, 8, 640);
        var washImg = document.createElement('img');
        washImg.alt = '';
        washImg.src = wash.toDataURL('image/png');
        washImg.style.cssText = 'position:absolute;left:0;top:0;width:100%;height:100%;z-index:0;';
        card.append(washImg);

        var kicker = 'CAMPUSMATCH  ·  ' + t('cm.shareBrand');
        if (snow) kicker = t('cm.shareFest') + '  ·  ' + kicker;
        card.append(textEl('p', 'position:relative;z-index:2;margin:0 0 22px;font-size:11px;letter-spacing:.16em;color:' + (snow ? '#d7f4ff' : THEME.sub) + ';', kicker));

        var title = textEl('h2', 'position:relative;z-index:2;margin:0;font-size:' + titleSize(data.title) + ';line-height:1.02;font-weight:800;letter-spacing:-0.03em;word-break:break-word;', data.title);
        var cat = textEl('p', 'position:relative;z-index:2;margin:10px 0 0;font-size:13px;letter-spacing:.16em;color:#f7f7f5;text-shadow:0 2px 10px #0c0c0f;', data.category || '');
        card.append(title, cat);

        var art = document.createElement('div');
        art.style.cssText = 'position:relative;z-index:1;margin:-78px -24px -28px;';
        art.append(shape(snow));
        card.append(art);

        var facts = document.createElement('div');
        facts.style.cssText = 'position:relative;z-index:2;';
        var head = document.createElement('div');
        head.style.cssText = 'display:flex;justify-content:space-between;align-items:flex-end;gap:16px;';
        if (data.when) head.append(textEl('p', 'margin:0;flex:1;min-width:0;font-size:28px;line-height:1.15;font-weight:800;word-break:break-word;', data.when));
        if (data.place) head.append(textEl('p', 'margin:0;max-width:46%;text-align:right;font-size:28px;line-height:1.15;font-weight:800;word-break:break-word;', data.place));
        var body = document.createElement('div');
        body.style.cssText = 'display:flex;justify-content:space-between;align-items:stretch;gap:16px;margin-top:16px;';
        var left = document.createElement('div');
        left.style.cssText = 'min-width:0;flex:1;display:flex;flex-direction:column;justify-content:space-between;min-height:92px;';
        var extra = [data.fee, (data.seats || '') + ' ' + t('cm.people'), data.who].filter(Boolean).join('  ·  ');
        if (extra) left.append(textEl('p', 'margin:0;font-size:18px;line-height:1.35;color:' + THEME.sub + ';', extra));
        var host = [data.host, data.school].filter(Boolean).join('  ·  ');
        if (host) left.append(textEl('p', 'margin:0;font-size:18px;line-height:1.35;color:#f7f7f5;', host));
        left.append(textEl('p', 'margin:0;font-size:15px;letter-spacing:.08em;color:' + THEME.sub + ';', t('cm.shareCta')));
        var right = document.createElement('div');
        right.style.cssText = 'text-align:right;flex:none;';
        var qr = document.createElement('img');
        qr.alt = '';
        qr.width = 92;
        qr.height = 92;
        qr.src = qrDataUrl(url);
        qr.style.cssText = 'width:92px;height:92px;background:#fff;display:inline-block;';
        right.append(qr);
        body.append(left, right);
        facts.append(head, body);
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
            var snow = snowOn(data);
            var stage = buildCard(data, planUrl(data.path || '/community'), snow);
            try {
                var canvas = await html2canvas(stage, { backgroundColor: '#050505', scale: 2, useCORS: true });
                showPreview(canvas.toDataURL('image/png'));
            } catch (e) {
                window.alert(t('cm.shareFail'));
            } finally {
                stage.remove();
            }
        });
    });
}());
