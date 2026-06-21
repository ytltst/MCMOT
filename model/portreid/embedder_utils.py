# -*- coding: utf-8 -*-

from pathlib import Path

import numpy as np
import torch

from model.portreid.modeling.baseline import build_port_reid_model


NUM_CLASSES = 47
INPUT_SIZE = (256, 256)

PIXEL_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
PIXEL_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


def load_checkpoint_model_state(weight_path):
    weight_path = Path(weight_path)

    if not weight_path.exists():
        raise FileNotFoundError(f"权重文件不存在：{weight_path}")

    try:
        checkpoint = torch.load(
            str(weight_path),
            map_location="cpu",
            weights_only=False,
        )
    except TypeError:
        checkpoint = torch.load(
            str(weight_path),
            map_location="cpu",
        )

    if isinstance(checkpoint, dict) and "model" in checkpoint:
        state_dict = checkpoint["model"]
    elif isinstance(checkpoint, dict) and "state_dict" in checkpoint:
        state_dict = checkpoint["state_dict"]
    elif isinstance(checkpoint, dict):
        state_dict = checkpoint
    else:
        raise RuntimeError("无法识别权重文件格式。")

    cleaned_state_dict = {}
    for key, value in state_dict.items():
        cleaned_state_dict[key.replace("module.", "")] = value

    return cleaned_state_dict


def build_model_and_load_weight(weight_path, device):
    model = build_port_reid_model(num_classes=NUM_CLASSES)
    state_dict = load_checkpoint_model_state(weight_path)

    missing_keys, unexpected_keys = model.load_state_dict(
        state_dict,
        strict=False,
    )

    if missing_keys:
        print("[警告] 以下模型参数没有从权重中加载：")
        for key in missing_keys:
            print("  missing:", key)

    if unexpected_keys:
        print("[警告] 权重中有以下多余参数没有被模型使用：")
        for key in unexpected_keys:
            print("  unexpected:", key)

    model.to(device)
    model.eval()

    return model
