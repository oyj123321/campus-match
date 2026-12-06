/* 找搭子分享卡：夜场海报。黑底、大标题、一条色面折带、底角放时间和地点。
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
            'cm.shareHint': '保存图片后发给你的朋友吧。卡片上没有学号和学校邮箱。',
            'cm.shareSave': '保存图片',
            'cm.shareFail': '卡片没生成，请再试一次',
            'cm.shareFest': '欢乐冰雪节',
            'cm.shareShake': '扫码来摇人',
            'cm.tab.shake': '摇人',
            'cm.shake.note': '备注'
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
        var cell = 20;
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

    var LOOK = {
        study: { wash: ['#1c5a96', '#0d2c52', '#050505'], tint: 'rgba(170, 224, 255, .62)', ink: '#e7f6ff', pose: { turn: -0.08 } },
        sport: { wash: ['#4a1428', '#180810', '#050505'], tint: 'rgba(255, 64, 96, .5)', ink: '#ffd5dc', pose: { turn: 0.09, mirror: true } },
        meal: { wash: ['#3d2612', '#160e08', '#050505'], tint: 'rgba(255, 168, 64, .5)', ink: '#ffe3bf', pose: { turn: 0.05, sy: 1.08 } },
        outing: { wash: ['#0c5a62', '#062428', '#050505'], tint: 'rgba(40, 220, 190, .5)', ink: '#c8fff2', pose: { turn: -0.1, sy: 0.96 } },
        show: { wash: ['#12325c', '#0a1830', '#050505'], tint: '', ink: '#d7f4ff' },
        game: { wash: ['#26124e', '#100818', '#050505'], tint: 'rgba(154, 92, 255, .52)', ink: '#e6d8ff', pose: { turn: -0.06, mirror: true, kx: 0.1 } }
    };

    function lookFor(data) {
        var kind = data && data.kind;
        if (LOOK[kind]) return LOOK[kind];
        var label = String((data && data.category) || '');
        var byName = {
            '学习': 'study', '學習': 'study', 'Study': 'study', 'Estudo': 'study',
            '运动': 'sport', '運動': 'sport', 'Sport': 'sport', 'Desporto': 'sport',
            '吃饭': 'meal', '吃飯': 'meal', 'Meal': 'meal', 'Refeição': 'meal',
            '出行': 'outing', 'Outing': 'outing', 'Saída': 'outing',
            '看演出 / 看展': 'show', 'Show or exhibit': 'show', 'Espetáculo ou exposição': 'show',
            '开黑': 'game', '開黑': 'game', 'Gaming': 'game', 'Jogo': 'game'
        };
        return LOOK[byName[label]] || LOOK.show;
    }

    function loadRibbon() {
        return new Promise(function (resolve, reject) {
            var img = new Image();
            img.onload = function () { resolve(img); };
            img.onerror = function () { reject(new Error('ribbon')); };
            img.src = '/static/brand/night-ribbon.png?v=3';
        });
    }

    function coverScale(w, h, pose) {
        var turn = pose.turn || 0;
        var c = Math.cos(turn);
        var s = Math.sin(turn);
        var m = pose.mirror ? -1 : 1;
        var sy = pose.sy || 1;
        var kx = pose.kx || 0;
        var ky = pose.ky || 0;
        var det = m * sy - kx * ky || 1;
        var corners = [[w / 2, h / 2], [w / 2, -h / 2], [-w / 2, h / 2], [-w / 2, -h / 2]];
        var need = 1;
        corners.forEach(function (p) {
            var x = c * p[0] + s * p[1];
            var y = -s * p[0] + c * p[1];
            var x2 = (sy * x - kx * y) / det;
            var y2 = (-ky * x + m * y) / det;
            need = Math.max(need, Math.abs(x2) / (w / 2), Math.abs(y2) / (h / 2));
        });
        return need * 1.02;
    }

    function shape(source, look) {
        var w = source.naturalWidth || source.width;
        var h = source.naturalHeight || source.height;
        var canvas = document.createElement('canvas');
        canvas.width = w;
        canvas.height = h;
        var ctx = canvas.getContext('2d');
        var pose = look && look.pose;
        if (!pose) {
            ctx.imageSmoothingEnabled = false;
            ctx.drawImage(source, 0, 0);
        } else {
            var scale = coverScale(w, h, pose);
            ctx.imageSmoothingEnabled = true;
            ctx.imageSmoothingQuality = 'high';
            ctx.translate(w / 2, h / 2);
            ctx.rotate(pose.turn || 0);
            ctx.transform(pose.mirror ? -1 : 1, pose.ky || 0, pose.kx || 0, pose.sy || 1, 0, 0);
            ctx.scale(scale, scale);
            ctx.drawImage(source, -w / 2, -h / 2, w, h);
            ctx.setTransform(1, 0, 0, 1, 0, 0);
        }
        if (look && look.tint) {
            var veil = document.createElement('canvas');
            veil.width = canvas.width;
            veil.height = canvas.height;
            var veilCtx = veil.getContext('2d');
            veilCtx.drawImage(canvas, 0, 0);
            veilCtx.globalCompositeOperation = 'source-in';
            veilCtx.fillStyle = look.tint;
            veilCtx.fillRect(0, 0, veil.width, veil.height);
            ctx.globalCompositeOperation = 'soft-light';
            ctx.drawImage(veil, 0, 0);
            ctx.globalCompositeOperation = 'source-over';
        }
        var img = document.createElement('img');
        img.alt = '';
        img.src = canvas.toDataURL('image/png');
        img.style.cssText = 'display:block;width:100%;height:auto;';
        return img;
    }

    function schoolName(name) {
        if (!name) return '';
        return (typeof window.tSchool === 'function') ? window.tSchool(name) : name;
    }

    function degreeName(key) {
        if (!key) return '';
        var label = t('edu.' + key);
        return label && label !== ('edu.' + key) ? label : '';
    }

    function textEl(tag, css, value) {
        var node = document.createElement(tag);
        node.style.cssText = css;
        node.textContent = value || '';
        return node;
    }

    function buildCard(data, url, snow, ribbon) {
        var stage = document.createElement('div');
        stage.style.cssText = 'position:fixed;left:-4000px;top:0;width:360px;background:#050505;color:' + THEME.ink + ';font-family:"Segoe UI","Microsoft YaHei",sans-serif;';
        var card = document.createElement('div');
        card.style.cssText = 'position:relative;background:#050505;padding:26px 24px 22px;overflow:hidden;';
        var wash = document.createElement('canvas');
        wash.width = 8;
        wash.height = 640;
        var washCtx = wash.getContext('2d');
        var look = lookFor(data);
        var washInk = washCtx.createLinearGradient(0, 0, 0, 640);
        washInk.addColorStop(0, look.wash[0]);
        washInk.addColorStop(0.42, look.wash[1]);
        washInk.addColorStop(1, look.wash[2]);
        washCtx.fillStyle = washInk;
        washCtx.fillRect(0, 0, 8, 640);
        var washImg = document.createElement('img');
        washImg.alt = '';
        washImg.src = wash.toDataURL('image/png');
        washImg.style.cssText = 'position:absolute;left:0;top:0;width:100%;height:100%;z-index:0;';
        card.append(washImg);

        var kicker = 'CAMPUSMATCH  ·  ' + t('cm.shareBrand');
        if (snow) kicker = t('cm.shareFest') + '  ·  ' + kicker;
        card.append(textEl('p', 'position:relative;z-index:2;margin:0 0 14px;font-size:11px;letter-spacing:.16em;color:' + (snow ? look.ink : THEME.sub) + ';', kicker));

        var title = textEl('h2', 'position:relative;z-index:2;margin:0;font-size:' + titleSize(data.title) + ';line-height:1.02;font-weight:800;letter-spacing:-0.03em;word-break:break-word;text-shadow:0 2px 18px #050505;', data.title);
        var catLabel = data.mode === 'person' ? t('cm.tab.shake') : (data.category || '');
        var cat = textEl('p', 'position:relative;z-index:2;margin:6px 0 0;font-size:13px;letter-spacing:.08em;color:' + look.ink + ';', catLabel);
        card.append(title, cat);

        var art = document.createElement('div');
        art.style.cssText = 'position:relative;z-index:1;margin:10px 0 12px;';
        art.append(shape(ribbon, look));
        card.append(art);

        var facts = document.createElement('div');
        facts.style.cssText = 'position:relative;z-index:2;';
        var head = document.createElement('div');
        head.style.cssText = 'display:flex;justify-content:space-between;align-items:flex-end;gap:16px;';
        if (data.mode === 'person') {
            var line = data.about || data.note || '';
            if (line) head.append(textEl('p', 'margin:0;font-size:22px;line-height:1.25;font-weight:800;word-break:break-word;', line));
        } else {
            if (data.when) head.append(textEl('p', 'margin:0;flex:1;min-width:0;font-size:28px;line-height:1.15;font-weight:800;word-break:break-word;', data.when));
            if (data.place) head.append(textEl('p', 'margin:0;max-width:46%;text-align:right;font-size:28px;line-height:1.15;font-weight:800;word-break:break-word;', data.place));
        }
        var body = document.createElement('div');
        body.style.cssText = 'display:flex;justify-content:space-between;align-items:stretch;gap:16px;margin-top:16px;';
        var left = document.createElement('div');
        left.style.cssText = 'min-width:0;flex:1;display:flex;flex-direction:column;justify-content:flex-end;gap:8px;min-height:92px;';
        if (data.mode === 'person') {
            if (data.about && data.note) left.append(textEl('p', 'margin:0;font-size:15px;line-height:1.35;color:' + THEME.sub + ';word-break:break-word;', data.note));
            var who = [schoolName(data.school), degreeName(data.degree)].filter(Boolean).join('  ·  ');
            if (who) left.append(textEl('p', 'margin:0;font-size:16px;line-height:1.35;color:#f7f7f5;', who));
        } else {
            var extra = [data.fee, (data.seats || '') + ' ' + t('cm.people'), data.who].filter(Boolean).join('  ·  ');
            if (extra) left.append(textEl('p', 'margin:0;font-size:18px;line-height:1.35;color:' + THEME.sub + ';', extra));
            var host = [data.host, data.school].filter(Boolean).join('  ·  ');
            if (host) left.append(textEl('p', 'margin:0;font-size:18px;line-height:1.35;color:#f7f7f5;', host));
        }
        left.append(textEl('p', 'margin:0;font-size:15px;letter-spacing:.08em;color:' + THEME.sub + ';', t(data.mode === 'person' ? 'cm.shareShake' : 'cm.shareCta')));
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

    function showPreview(dataUrl, filename, options) {
        options = options || {};
        var old = document.getElementById('cm-share-preview');
        if (old) old.remove();
        var root = document.createElement('div');
        root.id = 'cm-share-preview';
        root.style.cssText = 'position:fixed;inset:0;z-index:80;background:' + THEME.veil + ';display:flex;align-items:center;justify-content:center;padding:20px;';
        var panel = document.createElement('div');
        panel.style.cssText = 'background:#16161a;color:' + THEME.ink + ';border-radius:16px;padding:18px;max-width:420px;width:100%;';
        var heading = textEl('h3', 'margin:0 0 8px;font-size:18px;', options.heading || t('cm.shareReady'));
        var hint = textEl('p', 'margin:0 0 12px;color:' + THEME.hint + ';font-size:13px;line-height:1.6;', options.hint || t('cm.shareHint'));
        var image = document.createElement('img');
        image.src = dataUrl;
        image.alt = t('cm.share');
        image.style.cssText = 'width:100%;height:auto;border-radius:8px;';
        var save = document.createElement('a');
        save.href = dataUrl;
        save.download = filename || 'campusmatch-plan.png';
        save.textContent = t('cm.shareSave');
        save.style.cssText = 'display:inline-block;margin-top:12px;padding:9px 15px;background:' + THEME.saveBg + ';color:' + THEME.saveInk + ';border-radius:8px;text-decoration:none;';
        var close = document.createElement('button');
        close.type = 'button';
        close.textContent = '关闭';
        close.style.cssText = 'margin:12px 0 0 8px;padding:9px 15px;border:1px solid ' + THEME.closeBorder + ';background:transparent;border-radius:8px;color:' + THEME.ink + ';';
        close.addEventListener('click', function () { root.remove(); });
        root.addEventListener('click', function (event) { if (event.target === root) root.remove(); });
        panel.append(heading, hint, image, save, close);
        if (options.gift) {
            var keep = document.createElement('a');
            keep.href = '/#step1-card';
            keep.textContent = t('xm.gift.btn');
            keep.style.cssText = 'display:inline-block;margin:12px 0 0 8px;padding:9px 15px;background:#f3efe6;color:#1c1b19;border-radius:999px;text-decoration:none;font-weight:700;';
            keep.addEventListener('click', function () { root.remove(); });
            panel.append(keep);
        }
        root.append(panel);
        document.body.append(root);
    }

    window.cmOpenPoster = async function (data) {
        if (typeof html2canvas !== 'function') return;
        var snow = snowOn(data);
        var ribbon = await loadRibbon();
        var stage = buildCard(data, planUrl(data.path || '/community/shake'), snow, ribbon);
        try {
            var height = stage.offsetHeight || 640;
            var scale = Math.max(3, Math.min(6, Math.floor(4096 / height)));
            var canvas = await html2canvas(stage, { backgroundColor: '#050505', scale: scale, useCORS: true });
            showPreview(canvas.toDataURL('image/png'), 'campusmatch-gift.png', data);
        } catch (e) {
            window.alert(t('cm.shareFail'));
        } finally {
            stage.remove();
        }
    };

    document.addEventListener('DOMContentLoaded', function () {
        var button = document.getElementById('cm-share');
        var node = document.getElementById('cm-share-data');
        if (!button || !node || typeof html2canvas !== 'function') return;
        var data = JSON.parse(node.textContent);
        button.addEventListener('click', async function () {
            var snow = snowOn(data);
            var ribbon = await loadRibbon();
            var stage = buildCard(data, planUrl(data.path || '/community'), snow, ribbon);
            try {
                var height = stage.offsetHeight || 640;
                var scale = Math.max(3, Math.min(6, Math.floor(4096 / height)));
                var canvas = await html2canvas(stage, { backgroundColor: '#050505', scale: scale, useCORS: true });
                showPreview(canvas.toDataURL('image/png'), data.mode === 'person' ? 'campusmatch-shake.png' : 'campusmatch-plan.png');
            } catch (e) {
                window.alert(t('cm.shareFail'));
            } finally {
                stage.remove();
            }
        });
    });
}());
