import os
import logging
from pathlib import Path

# import clip
import cv2

import pkg_resources

from PIL import Image
from torchvision.transforms import transforms

import os
import numpy as np
import torch
import torch.nn as nn
import timm
from torchvision import transforms
from loguru import logger

logger = logging.getLogger(__name__)

# 定义 SwinV2 模型的权重路径
SWINV2_TINY_WINDOW8_256_WTS = os.path.join(
    os.path.dirname(__file__), "weights", "best_model_bnneck_swinv2.pth"
)
# 输入尺寸
SWINV2_INPUT_SIZE = 256

def _batch(iterable, bs=1):
    l = len(iterable)
    for ndx in range(0, l, bs):
        yield iterable[ndx : min(ndx + bs, l)]

class Clip_Embedder(object):
    """
    Clip_Embedder loads a CLIP model of specified architecture, outputting a feature of size 1024.

    Params
    ------
    - model_name (optional, str) : CLIP model to use
    - model_wts_path (optional, str): Optional specification of path to CLIP model weights. Defaults to None and look for weights in `deep_sort_realtime/embedder/weights` or clip will download from internet into their own cache.
    - max_batch_size (optional, int) : max batch size for embedder, defaults to 16
    - bgr (optional, Bool) : boolean flag indicating if input frames are bgr or not, defaults to True
    - gpu (optional, Bool) : boolean flag indicating if gpu is enabled or not, defaults to True
    """

    def __init__(
        self,
        model_name="ViT-B/32",
        model_wts_path=None,
        max_batch_size=16,
        bgr=True,
        gpu=True,
    ):
        if model_wts_path is None:
            assert model_name in clip.available_models()

            weights_name = model_name.replace("/", "-")
            weights_path = (
                Path(__file__).parent.resolve() / "weights" / f"{weights_name}.pt"
            )
            if weights_path.is_file():
                model_wts_path = str(weights_path)
            else:
                model_wts_path = model_name

        self.device = "cuda" if gpu and torch.cuda.is_available() else "cpu"
        self.model, self.img_preprocess = clip.load(model_wts_path, device=self.device)
        self.model.eval()

        self.max_batch_size = max_batch_size
        self.bgr = bgr

        logger.info("Clip Embedder for Deep Sort initialised")
        logger.info(f"- gpu enabled: {gpu and torch.cuda.is_available()}")
        logger.info(f"- max batch size: {self.max_batch_size}")
        logger.info(f"- expects BGR: {self.bgr}")
        logger.info(f"- model name: {model_name}")

        # 预热模型
        zeros = np.zeros((100, 100, 3), dtype=np.uint8)
        self.predict([zeros])  # warmup

    def predict(self, np_images):
        """
        batch inference

        Params
        ------
        np_images : list of ndarray
            list of (H x W x C), bgr or rgb according to self.bgr

        Returns
        ------
        list of features (np.array with dim = 1024)
        """
        if not np_images:
            return []

        if self.bgr:
            np_images = [cv2.cvtColor(img, cv2.COLOR_BGR2RGB) for img in np_images]

        pil_images = [
            self.img_preprocess(Image.fromarray(rgb)).to(self.device)
            for rgb in np_images
        ]

        all_feats = []
        for this_batch in _batch(pil_images, bs=self.max_batch_size):
            batch = torch.stack(this_batch, 0)
            with torch.no_grad():
                feats = self.model.encode_image(batch)
            all_feats.extend(feats.cpu().data.numpy())
        return all_feats


# class SwinV2_Embedder(object):
#     """
#     SwinV2_Embedder 使用 swinv2_tiny_window8_256 模型从图像中提取特征向量。
#
#     参数
#     ------
#     - model_wts_path (optional, str) : 模型权重路径，默认为 embedder/weights/swinv2_tiny_window8_256.pth
#     - half (optional, Bool) : 是否使用半精度，默认为 False
#     - max_batch_size (optional, int) : 最大批次大小，默认为 16
#     - bgr (optional, Bool) : 输入图像是否为 BGR，默认为 True
#     - gpu (optional, Bool) : 是否使用 GPU，默认为 True
#     """
#
#     def __init__(
#         self,
#         model_wts_path=None,
#         half=False,
#         max_batch_size=16,
#         bgr=True,
#         gpu=True,
#     ):
#         if model_wts_path is None:
#             model_wts_path = SWINV2_TINY_WINDOW8_256_WTS
#         assert os.path.exists(
#             model_wts_path
#         ), f"SwinV2 model path {model_wts_path} does not exist!"
#
#         # 创建模型，去掉分类头以获取特征向量
#         self.model = timm.create_model(
#             'swinv2_tiny_window8_256',
#             pretrained=False,
#             num_classes=0  # 去掉分类头
#         )
#         state_dict = torch.load(model_wts_path, map_location='cpu')
#         self.model.load_state_dict(state_dict, strict=False)
#
#         self.gpu = gpu and torch.cuda.is_available()
#         if self.gpu:
#             self.model.cuda()  # 加载模型到 GPU
#             self.half = half
#             if self.half:
#                 self.model.half()
#         else:
#             self.half = False
#
#         self.model.eval()  # 设为评估模式，禁用 dropout 等层
#
#         self.max_batch_size = max_batch_size
#         self.bgr = bgr
#
#         # 定义预处理步骤
#         self.transform = transforms.Compose(
#             [
#                 transforms.ToPILImage(),
#                 transforms.Resize((SWINV2_INPUT_SIZE, SWINV2_INPUT_SIZE)),
#                 transforms.ToTensor(),
#                 transforms.Normalize(
#                     mean=[0.485, 0.456, 0.406],  # ImageNet 均值
#                     std=[0.229, 0.224, 0.225]    # ImageNet 标准差
#                 ),
#             ]
#         )
#
#         logger.info("SwinV2 Embedder for Deep Sort initialized")
#         logger.info(f"- gpu enabled: {self.gpu}")
#         logger.info(f"- half precision: {self.half}")
#         logger.info(f"- max batch size: {self.max_batch_size}")
#         logger.info(f"- expects BGR: {self.bgr}")
#
#         # 预热模型
#         zeros = np.zeros((100, 100, 3), dtype=np.uint8)
#         self.predict([zeros])
#
#     def preprocess(self, np_image):
#         """
#         对输入图像进行预处理：BGR 转 RGB，调整大小，归一化等。
#
#         参数
#         ----
#         np_image : ndarray
#             (H x W x C) 的图像
#
#         返回
#         ----
#         Torch Tensor
#         """
#         if self.bgr:
#             np_image_rgb = np_image[..., ::-1]
#         else:
#             np_image_rgb = np_image
#
#         # 应用预处理
#         input_image = self.transform(np_image_rgb)
#         return input_image
#
#     def predict(self, np_images):
#         """
#         批量推理，提取特征向量。
#
#         参数
#         ----
#         np_images : list of ndarray
#             图像列表，每个图像为 (H x W x C)，BGR 或 RGB 取决于 self.bgr
#
#         返回
#         ----
#         list of np.array
#             特征向量列表
#         """
#         all_feats = []
#
#         # 预处理所有图像
#         preproc_imgs = [self.preprocess(img) for img in np_images]
#
#         for this_batch in _batch(preproc_imgs, bs=self.max_batch_size):
#             this_batch = torch.stack(this_batch, dim=0)
#             if self.gpu:
#                 this_batch = this_batch.cuda()
#                 if self.half:
#                     this_batch = this_batch.half()
#             with torch.no_grad():
#                 output = self.model.forward(this_batch)
#
#             all_feats.extend(output.cpu().numpy())
#
#         return all_feats
class _SwinV2Bnneck(nn.Module):
    """
    这是一个内部辅助类，封装 SwinV2 Tiny + BNNeck 的前向推理过程。
    不包含分类器，用于提取与训练阶段一致的特征。
    """

    def __init__(self, base_model):
        super().__init__()
        self.base_model = base_model  # timm 创建的 SwinV2
        self.gap = nn.AdaptiveAvgPool2d((1, 1))

        # SwinV2 Tiny Window8 256 的输出通道数通常是 768
        emb_dim = self.base_model.num_features

        # BNNeck
        self.bottleneck = nn.BatchNorm1d(emb_dim)
        self.bottleneck.bias.requires_grad_(False)

    def forward(self, x):
        """
        BNNeck 前向：backbone.forward_features -> permute -> GAP -> flatten -> BN
        返回 [B, emb_dim] 的特征，用于 ReID 距离度量
        """
        # (B, 3, H, W) -> (B, H, W, C)
        x = self.base_model.forward_features(x)
        # (B, H, W, C) -> (B, C, H, W)
        x = x.permute(0, 3, 1, 2)
        # 自适应平均池化 -> (B, C, 1, 1)
        x = self.gap(x)
        # 展平 -> (B, C)
        f = torch.flatten(x, 1)
        # BNNeck -> (B, C)
        f_bn = self.bottleneck(f)
        return f_bn


class SwinV2_Embedder(object):
    """
    改进版 SwinV2_Embedder，内部集成了 BNNeck 用来对齐训练阶段的前向流程。

    与原始的“未修改版”名称、调用方式保持一致：
      - __init__ 参数（model_wts_path, half, max_batch_size, bgr, gpu）
      - preprocess(np_image)
      - predict(np_images)
    这样可在项目里被其他文件按照原方式调用。

    """

    def __init__(
        self,
        model_wts_path=None,
        half=False,
        max_batch_size=16,
        bgr=True,
        gpu=True,
    ):
        if model_wts_path is None:
            model_wts_path = SWINV2_TINY_WINDOW8_256_WTS
        assert os.path.exists(
            model_wts_path
        ), f"SwinV2 model path {model_wts_path} does not exist!"

        # 1) 创建基础 SwinV2 Tiny Window8 256 模型，不使用原始分类头
        base_model = timm.create_model(
            'swinv2_tiny_window8_256',
            pretrained=False,
            num_classes=0  # 去掉分类头
        )

        # 2) 加载（可能包含 classifier）但我们只需要用到 backbone 部分
        state_dict = torch.load(model_wts_path, map_location='cpu')
        base_model.load_state_dict(state_dict, strict=False)

        # 3) 封装一个带 BNNeck 的模型 (不含分类器)
        self.model = _SwinV2Bnneck(base_model)

        self.gpu = gpu and torch.cuda.is_available()
        if self.gpu:
            self.model.cuda()
            self.half = half
            if self.half:
                self.model.half()
        else:
            self.half = False

        self.model.eval()  # 评估模式

        self.max_batch_size = max_batch_size
        self.bgr = bgr

        # 4) 定义预处理步骤，与原版保持一致
        self.transform = transforms.Compose(
            [
                transforms.ToPILImage(),
                transforms.Resize((SWINV2_INPUT_SIZE, SWINV2_INPUT_SIZE)),
                transforms.ToTensor(),
                transforms.Normalize(
                    mean=[0.485, 0.456, 0.406],  # ImageNet 均值
                    std=[0.229, 0.224, 0.225],  # ImageNet 标准差
                ),
            ]
        )

        logger.info("SwinV2 Embedder for Deep Sort (BNNeck) initialized")
        logger.info(f"- gpu enabled: {self.gpu}")
        logger.info(f"- half precision: {self.half}")
        logger.info(f"- max batch size: {self.max_batch_size}")
        logger.info(f"- expects BGR: {self.bgr}")

        # 预热模型，避免第一次推理延迟
        zeros = np.zeros((100, 100, 3), dtype=np.uint8)
        self.predict([zeros])

    def preprocess(self, np_image):
        """
        对输入图像进行预处理：BGR 转 RGB，调整大小，归一化等。

        参数
        ----
        np_image : ndarray
            (H x W x C) 的图像

        返回
        ----
        Torch Tensor
        """
        if self.bgr:
            np_image_rgb = np_image[..., ::-1]
        else:
            np_image_rgb = np_image

        input_image = self.transform(np_image_rgb)
        return input_image

    def predict(self, np_images):
        """
        批量推理，提取特征向量。

        参数
        ----
        np_images : list of ndarray
            图像列表，每个图像为 (H x W x C)，BGR 或 RGB 取决于 self.bgr

        返回
        ----
        list of np.array
            特征向量列表，每个特征 shape = [emb_dim, ]
        """
        all_feats = []

        # 1) 预处理所有图像
        preproc_imgs = [self.preprocess(img) for img in np_images]

        # 2) 分批推理
        for this_batch in _batch(preproc_imgs, bs=self.max_batch_size):
            this_batch = torch.stack(this_batch, dim=0)  # => (B, 3, H, W)
            if self.gpu:
                this_batch = this_batch.cuda()
                if self.half:
                    this_batch = this_batch.half()

            with torch.no_grad():
                # 调用我们带 BNNeck 的 forward
                output = self.model.forward(this_batch)  # => (B, emb_dim)

            all_feats.extend(output.cpu().numpy())

        return all_feats