import test from 'node:test';
import assert from 'node:assert/strict';
import { getChartPalette, withChartTheme } from '../src/utils/chartTheme.js';

test('withChartTheme adapts axes, tooltips, pie borders, and slider dataZoom for dark and light modes', () => {
    const baseOption = {
        title: { text: '测试图表' },
        tooltip: { trigger: 'axis' },
        legend: { top: 0 },
        xAxis: { type: 'category', data: ['2026-01-01'] },
        yAxis: [{ type: 'value' }, { type: 'value' }],
        dataZoom: [{ type: 'inside' }, { type: 'slider' }],
        graphic: [{ type: 'text', style: { text: '10\n总数', fill: '#34445e' } }],
        series: [
            { type: 'line', data: [100], lineStyle: { color: '#ff0000' } },
            { type: 'pie', itemStyle: { borderColor: '#fff', borderWidth: 4 }, data: [{ name: 'A', value: 1 }] },
        ],
    };

    const dark = withChartTheme(baseOption, true);
    const darkPalette = getChartPalette(true);
    assert.equal(dark.backgroundColor, 'transparent');
    assert.equal(dark.tooltip.backgroundColor, darkPalette.tooltipBg);
    assert.equal(dark.xAxis.axisLabel.color, darkPalette.text);
    assert.equal(dark.yAxis.length, 2);
    assert.equal(dark.yAxis[1].splitLine.lineStyle.color, darkPalette.splitLine);
    assert.equal(dark.dataZoom[1].backgroundColor, darkPalette.sliderBg);
    assert.equal(dark.series[0].lineStyle.color, '#ff0000');
    assert.equal(dark.series[1].itemStyle.borderColor, darkPalette.surface);
    assert.equal(dark.graphic[0].style.fill, darkPalette.textStrong);

    const light = withChartTheme(baseOption, false);
    const lightPalette = getChartPalette(false);
    assert.equal(light.tooltip.backgroundColor, lightPalette.tooltipBg);
    assert.equal(light.series[1].itemStyle.borderColor, lightPalette.surface);
});
