/* Discrete, per-model stops. The track and labels use the same grid. */
(function () {
  'use strict';
  const descriptions = {
    '': '沿用此模型原有的回答设置',
    fast: '优先速度，适合查找信息或简单问答',
    minimal: '少量推理，适合快速判断',
    low: '简短推理，适合提取要点或整理材料',
    medium: '兼顾速度与分析，适合日常研读',
    high: '深入分析，适合比对材料或梳理争点',
    xhigh: '多步推理，适合核对复杂的证据关系',
    max: '充分推理，适合分析多重争点和复杂问题',
  };

  function mount(menu, onChange) {
    const control = menu.querySelector('#ask-brain-control');
    const track = control.querySelector('.ask-brain-track');
    const ticks = track.querySelector('.ask-brain-ticks');
    const labels = menu.querySelector('.ask-brain-labels');
    const title = menu.querySelector('#ask-brain-level');
    const description = menu.querySelector('#ask-brain-description');
    let levels = [], selected = 0, pointer = null, initial = 0;

    function show(index) {
      selected = Math.min(levels.length - 1, Math.max(0, index));
      const value = levels[selected];
      const label = labels.children[selected].textContent;
      title.textContent = label;
      description.textContent = descriptions[value];
      control.setAttribute('aria-valuenow', selected);
      control.setAttribute('aria-valuetext', label + '，' + descriptions[value]);
      track.style.setProperty('--depth-position', (100 * selected / (levels.length - 1)) + '%');
      for (let i = 0; i < levels.length; ++i) {
        labels.children[i].setAttribute('aria-pressed', String(i === selected));
        ticks.children[i].classList.toggle('filled', i < selected);
      }
    }
    function choose(index) {
      show(index);
      onChange(levels[selected]);
    }
    function preview(event) {
      const box = track.getBoundingClientRect();
      show(Math.round((event.clientX - box.left) * (levels.length - 1) / Math.max(box.width, 1)));
    }
    function release(cancelled) {
      if (pointer === null) return;
      const id = pointer;
      pointer = null;
      if (control.hasPointerCapture(id)) control.releasePointerCapture(id);
      if (cancelled) show(initial);
      else onChange(levels[selected]);
    }
    control.addEventListener('pointerdown', event => {
      if (event.button !== 0 || pointer !== null) return;
      event.preventDefault();
      control.focus({preventScroll:true});
      pointer = event.pointerId;
      initial = selected;
      control.setPointerCapture(pointer);
      preview(event);
    });
    control.addEventListener('pointermove', event => {
      if (event.pointerId === pointer) preview(event);
    });
    control.addEventListener('pointerup', event => {
      if (event.pointerId === pointer) {
        preview(event);
        release(false);
      }
    });
    for (const type of ['pointercancel', 'lostpointercapture']) {
      control.addEventListener(type, event => { if (event.pointerId === pointer) release(true); });
    }
    control.addEventListener('keydown', event => {
      const keys = {
        ArrowRight: selected + 1, ArrowUp: selected + 1, PageUp: selected + 2, End: levels.length - 1,
        ArrowLeft: selected - 1, ArrowDown: selected - 1, PageDown: selected - 2, Home: 0,
      };
      if (!Object.hasOwn(keys, event.key) || pointer !== null) return;
      event.preventDefault();
      event.stopPropagation();
      choose(keys[event.key]);
    });
    return {
      setValue(value, options, names) {
        if (levels.join('|') !== options.join('|')) {
          release(true);
          levels = options;
          control.setAttribute('aria-valuemax', levels.length - 1);
          menu.style.setProperty('--depth-stops', levels.length);
          ticks.replaceChildren();
          labels.replaceChildren();
          levels.forEach((key, index) => {
            ticks.append(document.createElement('i'));
            const button = document.createElement('button');
            button.type = 'button';
            button.tabIndex = -1; // One tab stop for the slider, all values available via arrows.
            button.textContent = names[key];
            button.addEventListener('click', () => {
              control.focus({preventScroll:true});
              choose(index);
            });
            labels.append(button);
          });
        }
        if (pointer === null) show(levels.indexOf(value));
      },
      stop() { release(true); },
    };
  }
  window.StellaReasoningSlider = {mount};
})();
