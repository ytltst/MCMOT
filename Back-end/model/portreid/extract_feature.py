# -*- coding: utf-8 -*-

import argparse
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image

from model.portreid.modeling.baseline import build_port_reid_model


# =========================
# 默认路径：可以直接改这里
# =========================

DEFAULT_WEIGHT_PATH = r"weights/resnet50_checkpoint_2040.pt"
DEFAULT_IMAGE_PATH = r"test_images/0007_c002_20260413083723_001.jpg"

NUM_CLASSES = 47
INPUT_SIZE = (256, 256)

PIXEL_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
PIXEL_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


def get_device():
    if torch.cuda.is_available():
        return torch.device("cuda")
    return torch.device("cpu")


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
        new_key = key.replace("module.", "")
        cleaned_state_dict[new_key] = value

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


def preprocess_image(image_path):
    image_path = Path(image_path)

    if not image_path.exists():
        raise FileNotFoundError(f"图片不存在：{image_path}")

    img = Image.open(str(image_path)).convert("RGB")
    img = img.resize(INPUT_SIZE, Image.BILINEAR)

    arr = np.asarray(img).astype(np.float32) / 255.0

    arr = (arr - PIXEL_MEAN) / PIXEL_STD

    arr = arr.transpose(2, 0, 1)

    tensor = torch.from_numpy(arr).float().unsqueeze(0)

    return tensor


def extract_feature(
    image_path,
    weight_path=DEFAULT_WEIGHT_PATH,
    normalize=True,
):
    """
    输入：
        image_path: 车辆小图路径
        weight_path: resnet50_checkpoint_2040.pt 路径
        normalize: 是否做 L2 normalize

    输出：
        numpy.ndarray，shape = (2048,)

    当前默认输出：
        BNNeck 后的特征，并进行 L2 normalize。
        这与你当前 BoT 测试配置 TEST.NECK_FEAT='after', TEST.FEAT_NORM='yes' 保持一致。
    """
    device = get_device()

    model = build_model_and_load_weight(weight_path, device)

    tensor = preprocess_image(image_path)
    tensor = tensor.to(device)

    with torch.no_grad():
        feature = model(tensor)

        if normalize:
            feature = F.normalize(feature, p=2, dim=1)

    feature = feature.squeeze(0).detach().cpu().numpy()

    return feature


def main():
    parser = argparse.ArgumentParser(description="Port vehicle ReID feature extractor")

    parser.add_argument(
        "--image",
        default=DEFAULT_IMAGE_PATH,
        type=str,
        help="输入车辆小图路径",
    )

    parser.add_argument(
        "--weight",
        default=DEFAULT_WEIGHT_PATH,
        type=str,
        help="模型权重路径",
    )

    parser.add_argument(
        "--no-normalize",
        action="store_true",
        help="如果加这个参数，则不做 L2 normalize",
    )

    args = parser.parse_args()

    feature = extract_feature(
        image_path=args.image,
        weight_path=args.weight,
        normalize=not args.no_normalize,
    )

    print("=" * 80)
    print("图片路径：", args.image)
    print("权重路径：", args.weight)
    print("特征维度：", feature.shape)
    print("特征类型：BNNeck after + L2 normalize" if not args.no_normalize else "BNNeck after, no normalize")
    print()
    print("前 20 维预览：")
    print(feature[:20])
    print()
    print("完整特征向量变量已经由 extract_feature() 返回。")
    print("=" * 80)


if __name__ == "__main__":
    main()