/** ECharts themes for charts that don't set their own colours. An option always wins over these. */
import { palette } from '../theme'

const build = (ink: string, dim: string, line: string, ground: string, series: string[], up: string, down: string) => {
  const axis = {
    axisLine: { lineStyle: { color: dim } },
    axisTick: { lineStyle: { color: dim } },
    axisLabel: { color: dim },
    nameTextStyle: { color: dim },
    splitLine: { lineStyle: { color: line } },
  }
  return {
    color: series,
    textStyle: { fontFamily: 'Inter, sans-serif' },
    legend: { textStyle: { color: dim } },
    tooltip: { backgroundColor: ground, borderColor: line, textStyle: { color: ink } },
    categoryAxis: { ...axis, splitLine: { show: false } },
    valueAxis: axis,
    timeAxis: axis,
    logAxis: axis,
    // Green for a rising day: ECharts' own default is the reverse.
    candlestick: { itemStyle: { color: up, color0: down, borderColor: up, borderColor0: down } },
  }
}

export const hundred = {
  light: build('#1f1535', '#5b5172', '#d9d4e8', '#ffffff', ['#4a2a86', '#c77700', palette.bull, '#a79dcb', palette.info, palette.bear], '#0a7350', '#bd3413'),
  dark: build('#f3f0fc', '#b3a9cf', '#3b2f5c', '#211838', ['#c0b0f7', '#f5b433', '#55d3a0', '#8475b8', '#5cc8dc', '#ff8f70'], '#55d3a0', '#ff8f70'),
}
