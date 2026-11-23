export function getChartPalette(isDark) {
  return isDark
    ? {
        text: '#9fb0c7',
        textStrong: '#eaf0fa',
        axisLine: '#2b3952',
        splitLine: 'rgba(148, 163, 184, 0.12)',
        tooltipBg: 'rgba(17, 24, 39, 0.96)',
        tooltipBorder: '#2d3c56',
        tooltipText: '#eaf0fa',
        surface: '#111827',
        brand: '#5b8cff',
        brandAreaStart: 'rgba(91, 140, 255, 0.32)',
        brandAreaEnd: 'rgba(91, 140, 255, 0.02)',
        up: '#ff5c6a',
        down: '#2dd49f',
        sliderBg: 'rgba(22, 31, 49, 0.65)',
        sliderFiller: 'rgba(91, 140, 255, 0.2)',
        sliderBorder: '#26344d',
      }
    : {
        text: '#6f8098',
        textStrong: '#142238',
        axisLine: '#dbe3ef',
        splitLine: '#edf1f7',
        tooltipBg: 'rgba(255, 255, 255, 0.96)',
        tooltipBorder: '#dce5f2',
        tooltipText: '#1e293b',
        surface: '#ffffff',
        brand: '#3b6ef5',
        brandAreaStart: 'rgba(59, 110, 245, 0.24)',
        brandAreaEnd: 'rgba(59, 110, 245, 0.02)',
        up: '#e03e4b',
        down: '#129c72',
        sliderBg: '#f6f8fc',
        sliderFiller: 'rgba(59, 110, 245, 0.14)',
        sliderBorder: '#dfe6f2',
      };
}

function themeAxis(axis, palette, isX = false) {
  if (!axis || typeof axis !== 'object') return axis;
  return {
    ...axis,
    nameTextStyle: { color: palette.text, ...(axis.nameTextStyle || {}) },
    axisLine: {
      ...(axis.axisLine || {}),
      lineStyle: { color: palette.axisLine, ...(axis.axisLine?.lineStyle || {}) },
    },
    axisLabel: {
      ...(axis.axisLabel || {}),
      color: palette.text,
    },
    splitLine: isX
      ? axis.splitLine
      : {
          show: axis.splitLine?.show !== false,
          ...(axis.splitLine || {}),
          lineStyle: { type: 'dashed', ...(axis.splitLine?.lineStyle || {}), color: palette.splitLine },
        },
  };
}

export function withChartTheme(option, isDark) {
  if (!option || typeof option !== 'object') return option;
  const palette = getChartPalette(isDark);

  const mapAxes = (axes, isX) =>
    Array.isArray(axes) ? axes.map(axis => themeAxis(axis, palette, isX)) : axes ? themeAxis(axes, palette, isX) : axes;

  const next = {
    ...option,
    backgroundColor: 'transparent',
    textStyle: { color: palette.text, ...(option.textStyle || {}) },
  };

  if (option.title && !Array.isArray(option.title)) {
    next.title = {
      ...option.title,
      textStyle: { color: palette.textStrong, fontWeight: 600, fontSize: 15, ...(option.title.textStyle || {}) },
      subtextStyle: { color: palette.text, ...(option.title.subtextStyle || {}) },
    };
  }

  if (option.legend && !Array.isArray(option.legend)) {
    next.legend = {
      ...option.legend,
      textStyle: { color: palette.text, ...(option.legend.textStyle || {}) },
      pageTextStyle: { color: palette.text, ...(option.legend.pageTextStyle || {}) },
    };
  }

  if (option.tooltip) {
    next.tooltip = {
      ...option.tooltip,
      backgroundColor: palette.tooltipBg,
      borderColor: palette.tooltipBorder,
      borderWidth: 1,
      textStyle: { color: palette.tooltipText, fontSize: 12, ...(option.tooltip.textStyle || {}) },
    };
  }

  if (option.xAxis) next.xAxis = mapAxes(option.xAxis, true);
  if (option.yAxis) next.yAxis = mapAxes(option.yAxis, false);

  if (Array.isArray(option.dataZoom)) {
    next.dataZoom = option.dataZoom.map(zoom =>
      zoom.type === 'slider'
        ? {
            ...zoom,
            backgroundColor: palette.sliderBg,
            fillerColor: palette.sliderFiller,
            borderColor: palette.sliderBorder,
            textStyle: { color: palette.text, ...(zoom.textStyle || {}) },
            dataBackground: {
              lineStyle: { color: palette.axisLine },
              areaStyle: { color: palette.splitLine },
              ...(zoom.dataBackground || {}),
            },
          }
        : zoom
    );
  }

  if (Array.isArray(option.series)) {
    next.series = option.series.map(series => {
      if (series?.type === 'pie' && series.itemStyle?.borderColor) {
        return {
          ...series,
          itemStyle: { ...series.itemStyle, borderColor: palette.surface },
        };
      }
      return series;
    });
  }

  if (Array.isArray(option.graphic)) {
    next.graphic = option.graphic.map(item =>
      item?.type === 'text' && item.style
        ? { ...item, style: { ...item.style, fill: palette.textStrong } }
        : item
    );
  }

  return next;
}
