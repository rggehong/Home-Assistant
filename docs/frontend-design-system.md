# SmartHome Platform 前端设计规范与 CSS 工程约束 (`docs/frontend-design-system.md`)

> 本规范适用于所有 H5 移动端（`app/static/h5.html`）与桌面端（`app/static/index.html`）页面、组件及样式开发，作为 **T-18 前端工程规范化** 与后续所有 UI 开发的强制验收基准。

---

## 1. 样式分层架构与加载顺序

H5 端样式严格按以下分层组织，**禁止**新增全量覆盖补丁文件（如 `*_polish.css`、`*_v2.css`、`*_theme_v21.css` 历史模式）：

1. **主题变量层**：`design_tokens.css`（唯一 Token 真源，桌面与 H5 共享）。
2. **核心壳层与公共组件层**：`h5_layout.css`（`.app-shell`、`.mobile-header.app-bar`、`.view-nav`、`.room-tabs`、`.primary-button` / `.secondary-button`、安全区与紧凑断点，**零 `!important`**）。
3. **历史基础与共享模块层**：`h5.css`、`scenes_alerts.css`、`automations.css`、`purifier.css`、`water_heater.css`（其中 5 份与 `index.html` 共享，改动须保桌面端零回归）。
4. **业务专属样式层**：`timers_v2.css`、`ezviz_center.css` 等，所有选择器必须带模块前缀（如 `.ezc-*`、`.tv2-*`、`.auto-*`），禁止污染全局标签或跨设备类名。

---

## 2. Design Tokens 与颜色规范

所有新增或修改的样式必须引用 `design_tokens.css` 变量，**禁止硬编码品牌色或重复覆盖 `:root` 公共变量**：

| 语义角色 | 规范 Token | 参考亮色值 | 使用场景 |
| :--- | :--- | :--- | :--- |
| 页面画布背景 | `var(--ds-bg-page)` | `#F5F5F7` | 全局页面底色 |
| 卡片表面 | `var(--ds-surface-card)` | `#FFFFFF` | 设备卡片、面板容器 |
| 凹槽/次级表面 | `var(--ds-surface-inset)` | `#F1F5F9` | 分段控件轨道、次级按钮 |
| 品牌主色 / 填充 | `var(--ds-brand)` / `var(--ds-brand-fill)` | `#007AFF` / `#0066CC` | 选中态、开启态电源、主确认按钮 |
| 主文字 / 次文字 | `var(--ds-text-primary)` / `var(--ds-text-secondary)` | `#1D1D1F` / `#64748B` | 标题、状态摘要、辅助说明 |
| 在线 / 成功 | `var(--sem-success)` | `#34C759` | 设备在线点、执行成功 |
| 告警 / 异常 | `var(--sem-danger)` / `var(--sem-warn)` | `#DC2626` / `#B45309` | 离线异常、高危删除确认 |

---

## 3. 统一 Z-Index 分层标尺

严禁随意编写魔数（如 `999`、`9999`），所有定位层叠必须使用 `design_tokens.css` 预定义标尺：

| Token | 数值 | 用途 |
| :--- | :---: | :--- |
| `--z-base` | `1` | 常规内容层（`.app-shell`） |
| `--z-sticky` | `15` | 页面内粘性操作栏（如 `.auto-editor-bar`） |
| `--z-nav` | `20` | 底部主导航栏（`.view-nav`） |
| `--z-toast` | `50` | 全局轻提示（`.toast`，确保高于底部导航） |
| `--z-sheet` | `1100` | 底部动作抽屉（Bottom Sheet） |
| `--z-modal` | `1200` | 标准模态弹窗（Dialog） |
| `--z-overlay` | `9500` | 模块级设置浮层 |
| `--z-portal-fs` | `2147483000` | 顶层全屏视频 Portal（`#ezcFsPortal`） |
| `--z-portal-lb` | `2147483100` | 顶层沉浸式大图预览 Portal（`#ezcLightboxPortal`） |
| `--z-portal-confirm` | `2147483200` | 顶层二次确认弹窗（`#ezcConfirmModal`） |

---

## 4. 导航、标题、图标与触控规范

1. **顶栏高度统一**：一级与二级页面 `.mobile-header.app-bar` 统一 `min-height: var(--ds-header-height, 52px)`，切换页面无纵向抖动。
2. **禁止重复标题**：二级页面已在顶栏展示设备名称时，卡片内部不得再重复展示大号设备名标题。
3. **二级及以上页面强制返回入口（与 `AGENTS.md` 同步）**：
   - 所有新增二级及以上页面（包括子视图、相册、事件、回放、设置、全屏预览）**必须**具备明确、统一、可见的线性左箭头返回入口，触控区 **`≥ 44×44px`**。
   - 统一通过 `SmartHomeUI.backStack` 与 `app_nav.js` 管理分层返回，禁止各模块私自新增竞争性 `popstate` 监听器。
4. **图标与业务语义**：
   - 禁止在普通用户界面混用 Emoji 表情图标，统一使用同风格线性 SVG 图标。
   - 禁止在普通设备卡片直接暴露内网 IP、底层协议枚举值或技术实现文案（统一收纳至「设备信息/诊断」抽屉）。
5. **交互与安全区**：
   - 所有主要可点击按钮触控区建议 `≥ 44×44px`（至少 `≥ 36px` 紧凑分段按钮）。
   - 底部导航、吸底栏、全屏与弹窗必须正确适配 `env(safe-area-inset-top / bottom / left / right)`，全屏/大图预览时必须经顶层 `document.body` Portal 隔离并隐藏底部主导航栏。

---

## 5. CSS 编写与验收门禁

- **禁止新增无必要 `!important`**（仅顶层 Portal 隔离或极少数第三方覆盖经评审允许）。
- **静态资源缓存刷新**：修改任何 `.css` / `.js` 后，必须同步递增 `h5.html`（及共享时 `index.html`）中的 `?v=N` 查询参数。
- **验收门禁**：每次样式治理必须通过 `tests/test_p5_frontend_assets.py`、9 页 H5 视觉与布局指标核验（`overflowX === 0`、无 `[object Object]`/`NaN`/`undefined` 泄漏）、桌面端 `/desktop` 回归；涉及 iOS 手势/全屏/音视频的改动须经真实 iPhone Safari / PWA 实机复核后方可销项。
