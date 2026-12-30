(function () {
  try {
    var theme = localStorage.getItem('ql_theme') || 'system';
    var dark = theme === 'dark' || (theme === 'system' && window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
    document.documentElement.classList.toggle('dark', dark);
    document.documentElement.setAttribute('data-theme', dark ? 'dark' : 'light');
    var conv = localStorage.getItem('ql_color_convention') || 'red_up';
    document.documentElement.setAttribute('data-color-convention', conv);
    var lang = localStorage.getItem('ql_lang') || 'zh';
    document.documentElement.setAttribute('lang', lang === 'en' ? 'en' : 'zh-CN');
  } catch (e) {}
})();
