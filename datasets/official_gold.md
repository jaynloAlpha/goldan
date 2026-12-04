# 央行净购金与矿产金的当期记录

[official_gold.csv](official_gold.csv) 摘录世界黄金协会（WGC）《Gold Demand Trends》每期首次发布的两个季度观测。数据提供方随时期包括 Metals Focus、GFMS 和 WGC。每行的 `source` 指向该季度报告或同期新闻稿；`available_date` 为 WGC 归档日期，粒度为日。2012Q1 采用有双方数据佐证的较晚[官方新闻稿日期](https://www.gold.org/news-and-events/press-releases/china-central-banks-and-etfs-underpin-demand-gold)。数据跨 2010Q1 至 2026Q3。2010Q3 的两项原始数据尚未核实，保留缺口。首个可组成连续四季的报告于 2011 年 11 月 17 日发布。

- `cb_tonnes` 是全球央行及其他官方部门的季度净购金吨数，负值表示净卖出。这个需求估计在部分时期包含未披露交易。2010–2011 年原表以供给侧 `Official sector sales` 报告净售时，转录反号。例如 [2010Q4 原表（第 19 页）](https://www.gold.org/sites/default/files/GDT_Q4_2010.pdf#page=19) 的 13.0 吨净售对应 CSV 的 −13.0 吨净购。
- `mine_tonnes` 是全球矿山当季产量（吨）。分母仅含矿产金，回收金和生产商套保单列于 WGC 报表。
- 每个季度使用其发布时的当季值；四个连续季度的净购金量之和除以同四季矿产金之和，才得到四季度强度。各期间公布的数据精度略有差异，以表格或原文精度为准。季度末到下一次报告发布之间继续使用可获得的四季窗口。
- 这条序列冻结各季度的首发值，因而衡量当时首次披露的购金强度。后报中的修订即使已经公开，也不会覆盖该序列。例如 [2026Q1 首报](https://www.gold.org/goldhub/research/gold-demand-trends/gold-demand-trends-q1-2026) 记录 243.7 吨，[2026Q2 报告](https://www.gold.org/goldhub/research/gold-demand-trends/gold-demand-trends-q2-2026) 将上一季度修订为 56.5 吨。这能复现旧信号，同时也使当前四季度读数可能与 WGC 最新版不同。

早期报告的取数位置是供需统计表中的季度列，或同份报告的 Central Banks、Supply 章节。年报同时出现全年合计和第四季度数字，CSV 使用第四季度。2018Q4 的净购金可交叉核对 [WGC 同日新闻稿](https://www.gold.org/news-and-events/press-releases/central-bank-buying-drives-growth-in-gold-demand-in-2018)，2016Q2 的统计附表可在 [SEC 披露的原表](https://www.sec.gov/Archives/edgar/data/1222333/000119312516679259/d404037dfwp.htm) 核对。
