import type { ThemeConfig } from 'antd'
import { theme as antdTheme } from 'antd'

/**
 * Design tokens for the "Hundred" theme in index.css.
 * `palette` is plain hex because ECharts and lightweight-charts can't read
 * CSS variables; its series colours are mid-tones that read on both grounds; `gold` is the interactive
 * accent (kept under that name so chart code needn't change).
 */
export const palette = {
  bg: '#140e24',
  bg1: '#1b132f',
  bg2: '#1b132f',
  bg3: '#2a1f49',
  line: '#3b2f5c',
  line2: '#57487f',
  fg: '#f3f0fc',
  fg2: '#d8d0ec',
  fg3: '#b3a9cf',
  fg4: '#978bb8',
  gold: '#8465cc',
  goldSoft: '#a08ee6',
  goldDeep: '#7a5cc0',
  bull: '#1f9468',
  bear: '#d9532f',
  ce: '#8465cc',
  pe: '#cc6a1a',
  violet: '#7f6fb8',
  amber: '#b87a00',
  info: '#1f8ba3',
} as const

const fontStack = "'Inter', ui-sans-serif, system-ui, sans-serif"
export const monoFont = "'Inter', ui-sans-serif, sans-serif"

const shared = {
  borderRadius: 8,
  borderRadiusSM: 6,
  borderRadiusLG: 10,
  controlHeight: 34,
  fontFamily: fontStack,
  fontSize: 14,
  wireframe: false,
}

export const darkTheme: ThemeConfig = {
  algorithm: antdTheme.darkAlgorithm,
  token: {
    ...shared,
    colorPrimary: '#c0b0f7',
    colorInfo: '#c0b0f7',
    colorSuccess: '#55d3a0',
    colorError: '#ff8f70',
    colorWarning: palette.amber,
    colorBgBase: palette.bg,
    colorTextBase: palette.fg,
    colorBgContainer: palette.bg2,
    colorBgElevated: palette.bg2,
    colorBgLayout: palette.bg,
    colorBorder: '#57487f',
    colorBorderSecondary: '#3b2f5c',
    colorTextSecondary: palette.fg2,
    colorTextTertiary: palette.fg3,
    colorTextQuaternary: palette.fg4,
    boxShadow: '0 4px 12px rgba(0,0,0,0.45)',
  },
  components: {
    Button: { primaryColor: '#1b1033', defaultShadow: 'none', primaryShadow: 'none', fontWeight: 500 },
    Card: { headerBg: 'transparent' },
    Table: { headerBg: palette.bg3, colorBgContainer: 'transparent', rowHoverBg: 'rgba(192,176,247,0.07)', cellFontSizeSM: 12 },
    Tabs: { itemSelectedColor: palette.fg, inkBarColor: palette.fg, itemHoverColor: palette.fg },
    Segmented: { itemSelectedBg: palette.bg3, trackBg: palette.bg1 },
    Statistic: { contentFontSize: 22, titleFontSize: 12 },
  },
}

export const lightTheme: ThemeConfig = {
  algorithm: antdTheme.defaultAlgorithm,
  token: {
    ...shared,
    colorPrimary: '#4a2a86',
    colorInfo: '#4a2a86',
    colorSuccess: '#0a7350',
    colorError: '#bd3413',
    colorWarning: '#a86a00',
    colorBgBase: '#ffffff',
    colorTextBase: '#1f1535',
    colorBgContainer: '#ffffff',
    colorBgElevated: '#ffffff',
    colorBgLayout: '#ffffff',
    colorBorder: '#a79dcb',
    colorBorderSecondary: '#d9d4e8',
    boxShadow: '0 4px 12px rgba(0,0,0,0.08)',
  },
  components: {
    Button: { defaultShadow: 'none', primaryShadow: 'none', fontWeight: 500 },
    Card: { headerBg: 'transparent' },
    Table: { headerBg: '#f1eff9', colorBgContainer: 'transparent', cellFontSizeSM: 12 },
    Tabs: { itemSelectedColor: '#1f1535', inkBarColor: '#1f1535' },
    Statistic: { contentFontSize: 22, titleFontSize: 12 },
  },
}
