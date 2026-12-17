/** 通用格式化工具 */

function pad(n) {
  return n < 10 ? '0' + n : '' + n;
}

/** ISO 时间 → MM-DD HH:mm（今年内省略年份） */
function formatTime(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (isNaN(d.getTime())) return String(iso).slice(0, 16).replace('T', ' ');
  const now = new Date();
  const base = pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' +
    pad(d.getHours()) + ':' + pad(d.getMinutes());
  if (d.getFullYear() !== now.getFullYear()) {
    return d.getFullYear() + '-' + base;
  }
  return base;
}

function formatSize(bytes) {
  const n = Number(bytes) || 0;
  if (n < 1024) return n + ' B';
  if (n < 1024 * 1024) return (n / 1024).toFixed(1) + ' KB';
  return (n / 1024 / 1024).toFixed(1) + ' MB';
}

/** 板块图标 key → 展示符号（无图片资源，用字符代替） */
const BOARD_ICONS = {
  scale: '⚖️',
  search: '🔍',
  car: '🚗',
  users: '🎈',
  run: '🏃',
  briefcase: '💼',
};

function boardIcon(icon) {
  return BOARD_ICONS[icon] || '📌';
}

const BOARD_SHORT = {
  dispute: '纠',
  lostfound: '失',
  carpool: '拼',
  hangout: '玩',
  proxy: '课',
  job: '兼',
};

function boardShort(key, name) {
  return BOARD_SHORT[key] || (name || '帖').slice(0, 1);
}

/** 给板块 / 类型补上展示用字段，避免 WXML 里写复杂逻辑。counts 形如 {boardKey: n} */
function decorateBoards(boards, counts) {
  const map = counts || {};
  return (boards || []).map((b) => ({
    key: b.key,
    name: b.name,
    icon: b.icon,
    iconText: boardIcon(b.icon),
    shortChar: boardShort(b.key, b.name),
    count: Number(map[b.key] || 0),
    desc: b.desc || '',
    color: b.color || 'ink',
    colorClass: 'k-' + (b.color || 'ink'),
    hint: b.hint || '',
    placeholder: b.placeholder || '',
    kinds: (b.kinds || []).map((k) => ({
      key: k.key,
      label: k.label,
      color: k.color,
      colorClass: 'k-' + (k.color || 'ink'),
      fields: k.fields || [],
      hint: k.hint || '',
      placeholder: k.placeholder || '',
      match: k.match || '',
    })),
  }));
}

/** kind 字段定义：{ kindKey: [{key,label}] } */
function buildFieldDefs(boards) {
  const map = {};
  (boards || []).forEach((b) => {
    (b.kinds || []).forEach((k) => {
      map[k.key] = k.fields || [];
    });
  });
  return map;
}

const KIND_LABELS = {
  lost: '寻物启事',
  found: '失物招领',
  carpool: '拼车',
  hangout: '约玩组局',
  proxy: '代课代跑',
  job: '兼职招聘',
  jobseek: '求兼职',
};

const STANCE_LABELS = {
  neutral: '留言',
  support: '支持',
  oppose: '反对',
  fact: '补充事实',
  party: '我是当事人',
};

const RISK_LEVEL_TEXT = {
  high: '高风险',
  medium: '需留意',
  low: '提示',
  none: '',
};

const CRED_LABELS = {
  verified: '有佐证',
  unilateral: '单方陈述',
  emotional: '情绪化表述',
};

const TRIGGER_LABELS = {
  initial: '初次分析',
  manual: '手动重分析',
  auto_fact: '评论补充事实，自动改判',
};

/** 拆分附件为图片 / 文件，并补全访问地址 */
function splitAttachments(list) {
  const images = [];
  const files = [];
  (list || []).forEach((a) => {
    const item = {
      id: a.id,
      url: a.url,
      fullUrl: require('./api.js').resolveUrl(a.url),
      name: a.name || '附件',
      size: a.size || 0,
      sizeText: formatSize(a.size || 0),
      isImage: !!a.is_image,
    };
    if (a.is_image) images.push(item);
    else files.push(item);
  });
  return { images, files };
}

function splitLines(text) {
  return String(text || '')
    .split(/\r?\n/)
    .map((s) => s.replace(/^[·•\-\s]+/, '').trim())
    .filter(Boolean);
}

module.exports = {
  formatTime,
  formatSize,
  boardIcon,
  boardShort,
  decorateBoards,
  buildFieldDefs,
  KIND_LABELS,
  STANCE_LABELS,
  RISK_LEVEL_TEXT,
  CRED_LABELS,
  TRIGGER_LABELS,
  splitAttachments,
  splitLines,
};
