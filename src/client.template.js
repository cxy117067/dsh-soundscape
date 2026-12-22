window.__ModuleLoader__.load({
  id: '@local/dsh-soundscape',
  factory(require) {
    const React = require('react');
    const h = React.createElement;

    // Filled by scripts/build_sounds.py. Each entry is a 32 kHz / 16-bit mono WAV.
    const SOUND_DATA = /*__SOUND_DATA__*/{};

    const SOUND_META = {
      tap:     { label: '点击', title: '轻触交互元素',         gain: 0.36, minGap: 55  },
      toggle:  { label: '切换', title: '开关、复制、模式切换', gain: 0.46, minGap: 70  },
      send:    { label: '发送', title: '发送消息',             gain: 0.62, minGap: 120 },
      think:   { label: '思考', title: '模型开始思考',         gain: 0.42, minGap: 220 },
      cancel:  { label: '取消', title: '取消或停止',           gain: 0.50, minGap: 160 },
      done:    { label: '完成', title: '一轮完成',             gain: 0.72, minGap: 420 },
      notify:  { label: '通知', title: '等待审批或提问',       gain: 0.68, minGap: 650 },
      error:   { label: '出错', title: '一轮执行失败',         gain: 0.68, minGap: 420 },
      startup: { label: '开场', title: '开场动机（试听用）',   gain: 0.56, minGap: 500 },
    };
    const PREVIEW_ORDER = ['tap', 'send', 'think', 'done', 'notify', 'error', 'toggle', 'cancel', 'startup'];
    const STORAGE_KEY = 'dsh-soundscape.settings.v1';
    const DEFAULT_SETTINGS = Object.freeze({ enabled: true, volume: 0.62 });

    function clampVolume(value) {
      const n = Number(value);
      if (!Number.isFinite(n)) return DEFAULT_SETTINGS.volume;
      return Math.min(1, Math.max(0, n));
    }

    function readSettings() {
      try {
        const raw = window.localStorage.getItem(STORAGE_KEY);
        if (!raw) return { ...DEFAULT_SETTINGS };
        const parsed = JSON.parse(raw);
        return {
          enabled: parsed && parsed.enabled !== false,
          volume: clampVolume(parsed && parsed.volume != null ? parsed.volume : DEFAULT_SETTINGS.volume),
        };
      } catch (_) {
        return { ...DEFAULT_SETTINGS };
      }
    }

    let settings = readSettings();
    const settingsSubscribers = new Set();

    function updateSettings(patch) {
      settings = {
        enabled: patch.enabled == null ? settings.enabled : !!patch.enabled,
        volume: patch.volume == null ? settings.volume : clampVolume(patch.volume),
      };
      try {
        window.localStorage.setItem(STORAGE_KEY, JSON.stringify(settings));
      } catch (_) {
        // A blocked localStorage should not silence the sounds.
      }
      for (const listener of [...settingsSubscribers]) {
        try { listener(); } catch (error) { console.error('[dsh-soundscape] settings listener failed', error); }
      }
    }

    function subscribeSettings(listener) {
      settingsSubscribers.add(listener);
      return () => settingsSubscribers.delete(listener);
    }

    let audio = null;
    let disabledAfterDispose = false;
    // Sessions that currently have a visible composer dock (main chat, sidechat, …).
    const activeSessions = new Map();
    const lastPlayed = Object.create(null);

    function decodeAsset(ctx, base64) {
      const binary = window.atob(base64);
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
      return new Promise((resolve, reject) => {
        ctx.decodeAudioData(bytes.buffer, resolve, reject);
      });
    }

    function kickAudio() {
      if (disabledAfterDispose) return null;
      if (audio) {
        if (audio.ctx.state === 'suspended') audio.ctx.resume().catch(() => {});
        return audio.ctx;
      }
      const Ctor = window.AudioContext || window.webkitAudioContext;
      if (!Ctor) return null;
      const ctx = new Ctor();
      const current = { ctx, buffers: new Map(), loading: null };
      audio = current;
      current.loading = Promise.all(
        Object.keys(SOUND_DATA).map(async (name) => {
          if (!SOUND_META[name]) return;
          const buffer = await decodeAsset(ctx, SOUND_DATA[name]);
          current.buffers.set(name, buffer);
        }),
      ).catch((error) => {
        console.error('[dsh-soundscape] unable to decode sound assets', error);
      });
      if (ctx.state === 'suspended') ctx.resume().catch(() => {});
      return ctx;
    }

    function play(name, options) {
      const meta = SOUND_META[name];
      if (!meta) return;
      const opts = options || {};
      const now = performance.now();
      if (!opts.force) {
        if (!settings.enabled || settings.volume <= 0.001) return;
        if (now - (lastPlayed[name] || 0) < meta.minGap) return;
      }
      lastPlayed[name] = now;
      const ctx = kickAudio();
      if (!ctx || !audio) return;
      const current = audio;
      const fire = () => {
        if (audio !== current || current.ctx.state !== 'running') return;
        const buffer = current.buffers.get(name);
        if (!buffer) return;
        const source = current.ctx.createBufferSource();
        source.buffer = buffer;
        const gain = current.ctx.createGain();
        const volume = opts.force ? Math.max(settings.volume, 0.55) : settings.volume;
        gain.gain.value = meta.gain * volume;
        source.connect(gain);
        gain.connect(current.ctx.destination);
        source.start();
      };
      const afterReady = () => {
        if (current.ctx.state === 'running') fire();
        else current.ctx.resume().then(fire).catch(() => {});
      };
      if (current.loading) current.loading.then(afterReady, () => {});
      else afterReady();
    }

    function shutdownAudio() {
      disabledAfterDispose = true;
      const current = audio;
      audio = null;
      if (current && current.ctx) {
        try { current.ctx.close().catch(() => {}); } catch (_) {}
      }
    }

    function semanticLabel(el) {
      // Read any of the common accessible labels or the visible text, not just the button glyph.
      const raw = [
        el.getAttribute('aria-label'),
        el.getAttribute('title'),
        el.getAttribute('data-tooltip'),
        el.getAttribute('data-testid'),
        el.getAttribute('name'),
        el.textContent,
      ].filter(Boolean).join(' ');
      return raw.replace(/\s+/g, ' ').trim().slice(0, 220);
    }

    function findInteractive(target) {
      if (!(target instanceof Element)) return null;
      if (target.closest('[data-dsh-sfx-ui]')) return null;
      const el = target.closest(
        'button, a[href], [role="button"], [role="menuitem"], [role="option"], [role="tab"], '
        + '[role="switch"], [role="checkbox"], input[type="checkbox"], summary',
      );
      if (!el) return null;
      if (el.matches('[disabled], [aria-disabled="true"]')) return null;
      return el;
    }

    function classifyClick(el) {
      const label = semanticLabel(el);
      if (/(发送|send|提交|submit)/i.test(label)) return 'send';
      if (/(停止|stop|取消|cancel|中止|abort)/i.test(label)) return 'cancel';
      if (/(复制|copy|已复制|copied)/i.test(label)) return 'toggle';
      if (
        el.getAttribute('role') === 'switch'
        || el.getAttribute('role') === 'checkbox'
        || el.hasAttribute('aria-pressed')
        || el.hasAttribute('aria-checked')
        || (el.tagName === 'INPUT' && el.type === 'checkbox')
      ) return 'toggle';
      return 'tap';
    }

    function installInput() {
      const unlock = () => {
        if (!settings.enabled) return;
        const ctx = kickAudio();
        if (ctx && ctx.state === 'suspended') ctx.resume().catch(() => {});
      };

      const onClick = (event) => {
        if (!settings.enabled) return;
        const el = findInteractive(event.target);
        if (!el) return;
        const kind = classifyClick(el);
        play(kind);
      };

      const onKeyDown = (event) => {
        if (!settings.enabled) return;
        if (event.key !== 'Enter' || event.repeat || event.isComposing) return;
        if (event.shiftKey || event.ctrlKey || event.metaKey || event.altKey) return;
        const target = event.target;
        if (!(target instanceof Element) || !target.isContentEditable) return;
        if (target.closest('[data-dsh-sfx-ui], [role="dialog"]')) return;
        play('send');
      };

      window.addEventListener('pointerdown', unlock, true);
      window.addEventListener('keydown', unlock, true);
      document.addEventListener('click', onClick, true);
      document.addEventListener('keydown', onKeyDown, false);
      return () => {
        window.removeEventListener('pointerdown', unlock, true);
        window.removeEventListener('keydown', unlock, true);
        document.removeEventListener('click', onClick, true);
        document.removeEventListener('keydown', onKeyDown, false);
      };
    }

    function installStatus(ctx) {
      const service = ctx.uiSession && ctx.uiSession.sessionStatus;
      if (!service) {
        console.error('[dsh-soundscape] uiSession.sessionStatus is unavailable');
        return () => {};
      }
      let known = new Map();
      let primed = false;

      const handle = () => {
        let snapshot;
        try {
          snapshot = service.getSnapshot();
        } catch (_) {
          return;
        }
        if (!snapshot) return;
        if (!primed) {
          primed = true;
          known = new Map(snapshot);
          return;
        }
        const now = performance.now();
        const next = new Map();
        for (const [id, state] of snapshot) {
          next.set(id, state);
          const previous = known.get(id);
          if (!previous || !state) continue;
          const isActive = activeSessions.has(id);
          const endedInFailure = !!(state.completionFailed || previous.completionFailed);
          if (isActive) {
            if (!previous.running && state.running) {
              // A send sound already carries the submit moment; do not stack a second blip on it.
              if (now - (lastPlayed.send || 0) > 450) play('think');
            }
            if (previous.running && !state.running) {
              // The explicit stop effect is the feedback for this ending; skip a redundant completion chime.
              if (now - (lastPlayed.cancel || 0) > 1200) play(endedInFailure ? 'error' : 'done');
            }
            if (!previous.pendingInteraction && state.pendingInteraction) play('notify');
          } else if (!previous.pendingInteraction && state.pendingInteraction) {
            play('notify');
          } else if (!previous.completionUnread && state.completionUnread) {
            play(endedInFailure ? 'error' : 'notify');
          }
        }
        known = next;
      };

      const unsubscribe = service.subscribe(handle);
      handle();
      return () => {
        try { unsubscribe(); } catch (_) {}
      };
    }

    function SoundIcon(props) {
      const children = [
        h('path', {
          key: 'cone',
          d: 'M4 9.5v5h3.5l4.5 3.5v-12L7.5 9.5H4z',
          fill: 'currentColor',
          stroke: 'none',
        }),
      ];
      if (props.muted) {
        children.push(h('path', { key: 'slash', d: 'M3.5 3.5l17 17' }));
      } else {
        children.push(h('path', { key: 'wave1', d: 'M15.5 9.2a4 4 0 0 1 0 5.6' }));
        children.push(h('path', { key: 'wave2', d: 'M18 6.8a7.5 7.5 0 0 1 0 10.4' }));
      }
      return h('svg', {
        viewBox: '0 0 24 24',
        width: 15,
        height: 15,
        fill: 'none',
        stroke: 'currentColor',
        strokeWidth: 1.8,
        strokeLinecap: 'round',
        strokeLinejoin: 'round',
        'aria-hidden': true,
        focusable: 'false',
        style: { display: 'block' },
      }, children);
    }

    const ROOT_STYLE = {
      display: 'inline-flex',
      alignItems: 'center',
      gap: '3px',
      padding: '2px 7px 2px 4px',
      borderRadius: '999px',
      border: '1px solid rgba(128, 128, 128, 0.28)',
      background: 'rgba(128, 128, 128, 0.10)',
      color: 'inherit',
      fontFamily: 'inherit',
      fontSize: '11px',
      lineHeight: '16px',
      whiteSpace: 'nowrap',
      userSelect: 'none',
      pointerEvents: 'auto',
      flex: 'none',
    };
    const ICON_BUTTON_STYLE = {
      display: 'inline-flex',
      alignItems: 'center',
      justifyContent: 'center',
      width: '22px',
      height: '22px',
      padding: 0,
      border: 'none',
      borderRadius: '999px',
      background: 'transparent',
      color: 'inherit',
      font: 'inherit',
      cursor: 'pointer',
      flex: 'none',
    };
    const SLIDER_STYLE = {
      width: '50px',
      height: '16px',
      margin: 0,
      accentColor: '#0d9488',
      cursor: 'pointer',
    };
    const PREVIEW_STYLE = {
      minWidth: '34px',
      padding: '1px 3px',
      border: 'none',
      borderRadius: '999px',
      background: 'transparent',
      color: 'inherit',
      font: 'inherit',
      fontSize: '11px',
      lineHeight: '16px',
      textAlign: 'center',
      cursor: 'pointer',
      opacity: 0.82,
      flex: 'none',
    };

    function SoundDock(props) {
      const settingsPair = React.useState(settings);
      const current = settingsPair[0];
      const setCurrent = settingsPair[1];
      const labelPair = React.useState('试听');
      const previewLabel = labelPair[0];
      const setPreviewLabel = labelPair[1];
      const previewIndex = React.useRef(0);
      const previewTimer = React.useRef(null);

      React.useEffect(() => subscribeSettings(() => setCurrent(settings)), []);

      React.useEffect(() => {
        const sessionId = props.sessionId || null;
        if (!sessionId) return undefined;
        activeSessions.set(sessionId, (activeSessions.get(sessionId) || 0) + 1);
        return () => {
          const count = (activeSessions.get(sessionId) || 1) - 1;
          if (count <= 0) activeSessions.delete(sessionId);
          else activeSessions.set(sessionId, count);
        };
      }, [props.sessionId]);

      React.useEffect(() => () => {
        if (previewTimer.current) clearTimeout(previewTimer.current);
      }, []);

      const toggleEnabled = () => {
        if (current.enabled) {
          play('toggle', { force: true });
          updateSettings({ enabled: false });
        } else {
          updateSettings({ enabled: true });
          play('toggle');
        }
      };

      const previewNext = () => {
        const name = PREVIEW_ORDER[previewIndex.current % PREVIEW_ORDER.length];
        previewIndex.current += 1;
        play(name, { force: true });
        setPreviewLabel(SOUND_META[name].label);
        if (previewTimer.current) clearTimeout(previewTimer.current);
        previewTimer.current = setTimeout(() => {
          previewTimer.current = null;
          setPreviewLabel('试听');
        }, 1200);
      };

      const percent = Math.round(current.volume * 100);
      const previewTitle = '依次试听：' + PREVIEW_ORDER.map((name) => SOUND_META[name].label).join('、');

      return h('div', {
        'data-dsh-sfx-ui': '',
        role: 'group',
        'aria-label': 'DSH 交互音效控制',
        title: 'DSH 潮汐玻璃 · 交互音效',
        style: { ...ROOT_STYLE, opacity: current.enabled ? 0.94 : 0.62 },
      },
        h('button', {
          type: 'button',
          style: ICON_BUTTON_STYLE,
          'aria-label': current.enabled ? '关闭交互音效' : '开启交互音效',
          'aria-pressed': current.enabled,
          title: current.enabled ? '关闭交互音效' : '开启交互音效',
          onClick: toggleEnabled,
        }, h(SoundIcon, { muted: !current.enabled })),
        h('input', {
          type: 'range',
          min: 0,
          max: 100,
          step: 5,
          value: percent,
          'aria-label': '音效音量',
          title: '音效音量 ' + percent + '%',
          style: SLIDER_STYLE,
          onChange: (event) => updateSettings({ volume: Number(event.target.value) / 100 }),
          onPointerUp: () => { if (current.enabled) play('tap'); },
        }),
        h('button', {
          type: 'button',
          style: PREVIEW_STYLE,
          'aria-label': '试听交互音效',
          title: previewTitle,
          onClick: previewNext,
        }, previewLabel),
      );
    }

    function apply(ctx) {
      ctx.effect(() => {
        // A bundle can be disabled and re-enabled without a page reload.
        disabledAfterDispose = false;
        const removeInput = installInput();
        const removeStatus = installStatus(ctx);
        return () => {
          removeInput();
          removeStatus();
          activeSessions.clear();
          shutdownAudio();
        };
      }, 'dsh-soundscape: interactive audio');

      ctx.slots.inject('conversation.composer.dock', () => ctx.slots.register({
        name: 'conversation.composer.dock',
        id: 'dsh-soundscape',
        order: 60,
      }, SoundDock));
    }

    return {
      inject: ['slots', 'uiSession', 'uiSession.sessionStatus'],
      apply,
    };
  },
});
