export const money = value => Number.isFinite(value) ? value.toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2}) : '—';
export const color = value => value > 0 ? '#dc4b58' : value < 0 ? '#16a287' : '#42566f';
