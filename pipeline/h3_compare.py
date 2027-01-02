"""Build independent ComfyUI API workflow variants without submitting a job."""
import argparse
import copy
import json
from pathlib import Path

from build_workflows import apply_sol


def variants(wf):
    """Supports the native numbered graph emitted by build_workflows.build."""
    expected = {"1": "UNETLoader", "2": "LoraLoaderModelOnly", "6": "MiniMaxH3ImageToVideo",
                "9": "BasicScheduler", "10": "BasicGuider", "15": "SaveVideo",
                "16": "LoadImage", "17": "AIVideoH3MemoryBridge"}
    if ("18" in wf or any(wf.get(k, {}).get("class_type") != v for k, v in expected.items())
            or "fl2v_turbo_8step" not in wf["2"]["inputs"]["lora_name"]
            or any(wf[k]["inputs"]["model"] != ["2", 0] for k in ("9", "10"))
            or wf["2"]["inputs"]["model"] != ["1", 0]):
        raise ValueError("仅支持项目的 H3 图生视频 8 步 Turbo LoRA 工作流")
    result = {}
    for name in ("baseline", "turbo8", "base20", "sol"):
        graph = copy.deepcopy(wf)
        graph["15"]["inputs"]["filename_prefix"] = f"video/H3_compare/{name}"
        if name == "turbo8":
            graph["9"]["inputs"]["steps"] = 8
        elif name == "base20":
            del graph["2"]
            graph["9"]["inputs"].update(model=["1", 0], steps=20)
            graph["10"]["inputs"]["model"] = ["1", 0]
        elif name == "sol":
            apply_sol(graph)
        result[name] = graph
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="输出四套独立 H3 API 工作流，不提交任务")
    parser.add_argument("workflow", type=Path)
    parser.add_argument("out", type=Path, help="不存在的新目录")
    args = parser.parse_args()
    graphs = variants(json.loads(args.workflow.read_text(encoding="utf-8-sig")))
    args.out.mkdir(parents=True, exist_ok=False)
    for name, graph in graphs.items():
        path = args.out / f"{name}.json"
        path.write_text(json.dumps(graph, indent=2, ensure_ascii=False), encoding="utf-8")
        print(path)
