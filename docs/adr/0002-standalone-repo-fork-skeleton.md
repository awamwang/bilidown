# 独立仓库 BiliDown，不做多站点合一

BiliDown 是独立新仓库（`G:\Projects\workspace\BiliDown`），从 TGDown 复制骨架后删掉 `tg/` 层换成 `bili/` 层；不把 B 站做成 TGDown 的"站点插件"。

为什么：两个站点的领域模型差异太大（消息/频道/媒体 vs 视频/分P/合集/番剧），合一会让两边都变复杂。TGDown 的 `tdl` 双后端 fallback 决策树在新项目中被有意砍掉（见 ADR-0003），属于复制后应删除而非保留的部分。
