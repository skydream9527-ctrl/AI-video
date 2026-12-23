# 门店宣传灵感与素材库

这里存放 45 条可改写的短视频灵感。每条包含创意、角色、分镜和角色对话，供 Agent 写战役候选前检索，也供人直接打开浏览。

库内卖点只写类型和提示，不是某家门店的已确认事实。改写进 `creative_pool.json` 前，必须换成该店已确认的卖点编号和实拍照片。

## 查看

```sh
python pipeline/aiv.py library list
python pipeline/aiv.py library list --industry 餐饮咖啡
python pipeline/aiv.py library search 下班
python pipeline/aiv.py library show insp_01
```

用浏览器打开 [index.html](index.html) 可按行业筛选并阅读全文。增改条目后运行：

```sh
python pipeline/aiv.py library render
```

## 改写顺序

1. 先确认门店事实。
2. 按行业、模板或关键词挑选灵感。
3. 按该店卖点、照片、角色和禁说口径改写。
4. 把改写结果写入战役 `creative_pool.json`，再走现有企划确认。
