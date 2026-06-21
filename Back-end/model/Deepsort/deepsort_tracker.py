import logging  # 导入日志模块
from collections.abc import Iterable  # 导入可迭代对象接口

import cv2  # 导入 OpenCV 库
import numpy as np  # 导入 NumPy 库
import torch
import torch.nn.functional as F
from model.Deepsort.embedder.embedder_clip import SWINV2_TINY_WINDOW8_256_WTS
from model.portreid.embedder_utils import (
    INPUT_SIZE as PORTREID_INPUT_SIZE,
    PIXEL_MEAN as PORTREID_PIXEL_MEAN,
    PIXEL_STD as PORTREID_PIXEL_STD,
    build_model_and_load_weight as build_portreid_model_and_load_weight,
)

from model.Deepsort.embedder import SwinV2_Embedder

from model.Deepsort.deep_sort import nn_matching  # 导入最近邻匹配模块
from model.Deepsort.deep_sort.detection import Detection  # 导入检测类
from model.Deepsort.deep_sort.tracker import Tracker  # 导入跟踪器类
from model.Deepsort.utils.nms import non_max_suppression  # 导入非极大值抑制函数

logger = logging.getLogger(__name__)  # 获取当前模块的日志记录器

# 定义可选的嵌入器类型，包括新增的 "moco"
EMBEDDER_CHOICES = [
    "mobilenet",
    "torchreid",
    "clip_RN50",
    "clip_RN101",
    "clip_RN50x4",
    "clip_RN50x16",
    "clip_ViT-B/32",
    "clip_ViT-B/16",
    "moco",
    "swinv2",
    "portreid",
]


class PortReID_Embedder:
    """DeepSORT 内置适配器：统一使用港口车辆 ReID 模型提取外观特征。"""

    def __init__(self, model_wts_path, max_batch_size=16, bgr=True, gpu=True, normalize=True):
        self.device = torch.device("cuda" if gpu and torch.cuda.is_available() else "cpu")
        self.model = build_portreid_model_and_load_weight(model_wts_path, self.device)
        self.max_batch_size = max(1, int(max_batch_size))
        self.bgr = bgr
        self.normalize = normalize

    def preprocess(self, np_image):
        if np_image is None or np_image.size == 0:
            return None

        image = np_image
        if self.bgr:
            image = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)

        image = cv2.resize(image, PORTREID_INPUT_SIZE, interpolation=cv2.INTER_LINEAR)
        image = image.astype(np.float32) / 255.0
        image = (image - PORTREID_PIXEL_MEAN) / PORTREID_PIXEL_STD
        image = image.transpose(2, 0, 1)
        return torch.from_numpy(image).float()

    def predict(self, np_images):
        tensors = [self.preprocess(image) for image in np_images]
        valid_items = [(index, tensor) for index, tensor in enumerate(tensors) if tensor is not None]
        if not valid_items:
            return []

        features_by_index = {}
        with torch.no_grad():
            for start in range(0, len(valid_items), self.max_batch_size):
                batch_items = valid_items[start:start + self.max_batch_size]
                batch = torch.stack([item[1] for item in batch_items]).to(self.device)
                features = self.model(batch)
                if self.normalize:
                    features = F.normalize(features, p=2, dim=1)
                features = features.detach().cpu().numpy()

                for (original_index, _), feature in zip(batch_items, features):
                    features_by_index[original_index] = feature

        feature_dim = next(iter(features_by_index.values())).shape[0]
        zero_feature = np.zeros(feature_dim, dtype=np.float32)
        return [features_by_index.get(index, zero_feature) for index in range(len(np_images))]


class DeepSort(object):
    def __init__(
            self,
            max_iou_distance=0.7,  # 最大 IoU 距离阈值
            max_age=30,  # 最大年龄，超过该值的轨迹将被删除
            n_init=3,  # 初始化阶段的帧数
            nms_max_overlap=1.0,  # 非极大值抑制的最大重叠阈值
            max_cosine_distance=0.2,  # 余弦距离阈值
            nn_budget=None,  # 最近邻预算
            gating_only_position=False,  # 是否仅在位置上进行门控
            override_track_class=None,  # 是否覆盖默认的 Track 类
            embedder="mobilenet",  # 嵌入器类型，默认为 mobilenet
            half=True,  # 是否使用半精度
            bgr=True,  # 图像是否为 BGR 格式
            embedder_gpu=True,  # 嵌入器是否使用 GPU
            embedder_model_name=None,  # 嵌入器模型名称
            embedder_wts=None,  # 嵌入器权重路径
            polygon=False,  # 是否使用多边形检测
            today=None,  # 今天的日期
    ):
        """
        DeepSort 初始化方法
        参数说明：
        - max_iou_distance: IoU 距离阈值
        - max_age: 最大年龄
        - n_init: 初始化阶段的帧数
        - nms_max_overlap: NMS 最大重叠阈值
        - max_cosine_distance: 余弦距离阈值
        - nn_budget: 最近邻预算
        - gating_only_position: 是否仅在位置上进行门控
        - override_track_class: 是否覆盖默认的 Track 类
        - embedder: 嵌入器类型或自定义嵌入器实例
        - half: 是否使用半精度
        - bgr: 图像是否为 BGR 格式
        - embedder_gpu: 嵌入器是否使用 GPU
        - embedder_model_name: 嵌入器模型名称
        - embedder_wts: 嵌入器权重路径
        - polygon: 是否使用多边形检测
        - today: 今天的日期
        """
        self.nms_max_overlap = nms_max_overlap  # 设置 NMS 最大重叠阈值
        # 定义度量方式，这里使用余弦距离
        metric = nn_matching.NearestNeighborDistanceMetric(
            "cosine", max_cosine_distance, nn_budget
        )
        # 初始化跟踪器
        self.tracker = Tracker(
            metric,
            max_iou_distance=max_iou_distance,
            max_age=max_age,
            n_init=n_init,
            override_track_class=override_track_class,
            today=today,
            gating_only_position=gating_only_position,
        )

        # 初始化嵌入器
        if embedder is not None:
            if isinstance(embedder, str):
                if embedder not in EMBEDDER_CHOICES:
                    raise ValueError(f"Embedder {embedder} is not a valid choice.")  # 验证嵌入器类型
                if embedder == "mobilenet":
                    from src.deep_sort_realtime.embedder.embedder_pytorch import (
                        MobileNetv2_Embedder as Embedder,
                    )
                    self.embedder = Embedder(
                        half=half,  # 是否使用半精度
                        max_batch_size=16,  # 最大批次大小
                        bgr=bgr,  # 图像是否为 BGR 格式
                        gpu=embedder_gpu,  # 嵌入器是否使用 GPU
                        model_wts_path=embedder_wts,  # 嵌入器权重路径
                    )
                elif embedder == 'torchreid':
                    from src.deep_sort_realtime.embedder.embedder_pytorch import TorchReID_Embedder as Embedder
                    self.embedder = Embedder(
                        bgr=bgr,  # 图像是否为 BGR 格式
                        gpu=embedder_gpu,  # 嵌入器是否使用 GPU
                        model_name=embedder_model_name,  # 嵌入器模型名称
                        model_wts_path=embedder_wts,  # 嵌入器权重路径
                    )
                elif embedder.startswith('clip_'):
                    from src.deep_sort_realtime.embedder.embedder_clip import (
                        Clip_Embedder as Embedder,
                    )
                    model_name = "_".join(embedder.split("_")[1:])  # 提取模型名称
                    self.embedder = Embedder(
                        model_name=model_name,  # 模型名称
                        model_wts_path=embedder_wts,  # 模型权重路径
                        max_batch_size=16,  # 最大批次大小
                        bgr=bgr,  # 图像是否为 BGR 格式
                        gpu=embedder_gpu,  # 嵌入器是否使用 GPU
                    )
                elif embedder == 'moco':
                    from src.deep_sort_realtime.embedder.embedder_pytorch import (
                        MOCO_Embedder as Embedder,  # 导入 MOCO 嵌入器类
                    )
                    self.embedder = Embedder(
                        model_wts_path=embedder_wts,  # MOCO 模型权重路径
                        device='cuda' if embedder_gpu else 'cpu'  # 设置设备
                    )
                elif embedder == "swinv2":
                    self.embedder = SwinV2_Embedder(
                        model_wts_path=embedder_wts if embedder_wts else SWINV2_TINY_WINDOW8_256_WTS,
                        half=half,
                        max_batch_size=16,
                        bgr=bgr,
                        gpu=embedder_gpu,
                    )
                elif embedder == "portreid":
                    self.embedder = PortReID_Embedder(
                        model_wts_path=embedder_wts,
                        max_batch_size=16,
                        bgr=bgr,
                        gpu=embedder_gpu,
                    )
                else:
                    raise ValueError(f"Unsupported embedder type: {embedder}")  # 不支持的嵌入器类型
            else:
                # 假设 embedder 是一个自定义嵌入器实例，必须具有 predict 方法
                if not hasattr(embedder, 'predict') or not callable(embedder.predict):
                    raise TypeError("Custom embedder must have a callable 'predict' method.")  # 验证自定义嵌入器
                self.embedder = embedder  # 使用自定义嵌入器实例
        else:
            self.embedder = None  # 如果没有嵌入器，则设置为 None

        self.polygon = polygon  # 是否使用多边形检测
        # 记录初始化信息
        logger.info("DeepSort Tracker initialised")  # 记录初始化信息
        logger.info(f"- max age: {max_age}")  # 记录最大年龄
        logger.info(f"- appearance threshold: {max_cosine_distance}")  # 记录外观阈值
        logger.info(
            f'- nms threshold: {"OFF" if self.nms_max_overlap == 1.0 else self.nms_max_overlap}'
        )  # 记录 NMS 阈值
        logger.info(f"- max num of appearance features: {nn_budget}")  # 记录外观特征的最大数量
        logger.info(
            f'- overriding track class : {"No" if override_track_class is None else "Yes"}'
        )  # 记录是否覆盖 Track 类
        logger.info(f'- today given : {"No" if today is None else "Yes"}')  # 记录是否提供今天的日期
        logger.info(f'- in-build embedder : {"No" if self.embedder is None else "Yes"}')  # 记录是否使用内置嵌入器
        logger.info(f'- polygon detections : {"No" if polygon is False else "Yes"}')  # 记录是否使用多边形检测

    def update_tracks(self, raw_detections, embeds=None, frame=None, today=None, others=None, instance_masks=None):
        """
        运行多目标跟踪器，对给定序列执行跟踪。

        参数说明：
        - raw_detections: 检测结果，列表形式
        - embeds: 可选的嵌入特征
        - frame: 当前帧图像
        - today: 今天的日期
        - others: 其他与检测相关的信息
        - instance_masks: 实例掩码
        """
        if embeds is None:
            if self.embedder is None:
                raise Exception(
                    "Embedder not created during init so embeddings must be given now!")  # 如果没有嵌入器且没有提供嵌入特征，抛出异常
            if frame is None:
                raise Exception("either embeddings or frame must be given!")  # 如果没有嵌入器且没有提供帧图像，抛出异常

        assert isinstance(raw_detections, Iterable)  # 确保 raw_detections 是可迭代的

        if len(raw_detections) > 0:  # 如果有检测结果
            if not self.polygon:  # 如果不是多边形检测
                assert len(raw_detections[0][0]) == 4  # 确保每个检测框有 4 个坐标
                # 过滤掉宽度或高度小于等于0的检测框
                raw_detections = [d for d in raw_detections if d[0][2] > 0 and d[0][3] > 0]

                if embeds is None:
                    # 生成嵌入特征
                    embeds = self.generate_embeds(frame, raw_detections, instance_masks=instance_masks)

                # 创建检测对象
                detections = self.create_detections(raw_detections, embeds, instance_masks=instance_masks,
                                                    others=others)
            else:
                # 处理多边形检测
                polygons, bounding_rects = self.process_polygons(raw_detections[0])

                if embeds is None:
                    # 生成多边形嵌入特征
                    embeds = self.generate_embeds_poly(frame, polygons, bounding_rects)

                # 创建多边形检测对象
                detections = self.create_detections_poly(
                    raw_detections, embeds, bounding_rects,
                )
        else:
            detections = []  # 如果没有检测结果，则设置为空列表

        # 运行非极大值抑制
        boxes = np.array([d.ltwh for d in detections])  # 获取所有检测框
        scores = np.array([d.confidence for d in detections])  # 获取所有置信度
        if self.nms_max_overlap < 1.0:  # 如果 NMS 阈值小于1.0，则执行 NMS
            indices = non_max_suppression(boxes, self.nms_max_overlap, scores)  # 获取保留的检测框索引
            detections = [detections[i] for i in indices]  # 更新检测列表

        # 更新跟踪器
        self.tracker.predict()  # 进行预测步骤
        self.tracker.update(detections, today=today)  # 更新跟踪器状态

        return self.tracker.tracks  # 返回当前的跟踪轨迹

    def refresh_track_ids(self):
        self.tracker._next_id  # 刷新跟踪器的下一个 ID

    def generate_embeds(self, frame, raw_dets, instance_masks=None):
        """
        生成嵌入特征
        """
        crops, cropped_inst_masks = self.crop_bb(frame, raw_dets, instance_masks=instance_masks)  # 裁剪检测框
        if cropped_inst_masks is not None:
            masked_crops = []
            for crop, mask in zip(crops, cropped_inst_masks):
                masked_crop = np.zeros_like(crop)  # 创建与裁剪图像相同大小的全零图像
                masked_crop = masked_crop + np.array([123.675, 116.28, 103.53], dtype=crop.dtype)  # 添加均值
                masked_crop[mask] = crop[mask]  # 应用掩码
                masked_crops.append(masked_crop)  # 添加到列表中
            return self.embedder.predict(masked_crops)  # 使用嵌入器生成嵌入特征
        else:
            return self.embedder.predict(crops)  # 使用嵌入器生成嵌入特征

    def generate_embeds_poly(self, frame, polygons, bounding_rects):
        """
        生成多边形嵌入特征
        """
        crops = self.crop_poly_pad_black(frame, polygons, bounding_rects)  # 裁剪多边形区域
        return self.embedder.predict(crops)  # 使用嵌入器生成嵌入特征

    def create_detections(self, raw_dets, embeds, instance_masks=None, others=None):
        """
        创建检测对象列表
        """
        detection_list = []  # 初始化检测列表
        for i, (raw_det, embed) in enumerate(zip(raw_dets, embeds)):  # 遍历每个检测和对应的嵌入特征
            detection_list.append(
                Detection(
                    raw_det[0],  # 检测框
                    raw_det[1],  # 置信度
                    embed,  # 嵌入特征
                    class_name=raw_det[2] if len(raw_det) == 3 else None,  # 类别名称
                    instance_mask=instance_masks[i] if isinstance(instance_masks, Iterable) else instance_masks,  # 实例掩码
                    others=others[i] if isinstance(others, Iterable) else others,  # 其他信息
                )
            )
        return detection_list  # 返回检测列表

    def create_detections_poly(self, dets, embeds, bounding_rects):
        """
        创建多边形检测对象列表
        """
        detection_list = []  # 初始化检测列表
        dets.extend([embeds, bounding_rects])  # 将嵌入特征和边界矩形添加到检测信息中
        for raw_polygon, cl, score, embed, bounding_rect in zip(*dets):  # 遍历每个检测
            x, y, w, h = bounding_rect  # 获取边界矩形
            x = max(0, x)  # 确保 x 不小于0
            y = max(0, y)  # 确保 y 不小于0
            bbox = [x, y, w, h]  # 定义检测框
            detection_list.append(
                Detection(bbox, score, embed, class_name=cl, others=raw_polygon)  # 创建检测对象
            )
        return detection_list  # 返回检测列表

    @staticmethod
    def process_polygons(raw_polygons):
        """
        处理多边形检测，计算边界矩形
        """
        polygons = [
            [polygon[x: x + 2] for x in range(0, len(polygon), 2)]  # 将多边形点拆分为 (x, y) 坐标
            for polygon in raw_polygons
        ]
        bounding_rects = [
            cv2.boundingRect(np.array([polygon]).astype(int)) for polygon in polygons  # 计算边界矩形
        ]
        return polygons, bounding_rects  # 返回多边形和边界矩形

    @staticmethod
    def crop_bb(frame, raw_dets, instance_masks=None):
        """
        裁剪检测框区域
        """
        crops = []  # 初始化裁剪列表
        im_height, im_width = frame.shape[:2]  # 获取图像高度和宽度
        if instance_masks is not None:
            masks = []  # 初始化掩码列表
        else:
            masks = None  # 如果没有实例掩码，则设置为 None
        for i, detection in enumerate(raw_dets):  # 遍历每个检测
            l, t, w, h = [int(x) for x in detection[0]]  # 获取左、上、宽、高
            r = l + w  # 计算右边界
            b = t + h  # 计算下边界
            crop_l = max(0, l)  # 确保左边界不小于0
            crop_r = min(im_width, r)  # 确保右边界不超过图像宽度
            crop_t = max(0, t)  # 确保上边界不小于0
            crop_b = min(im_height, b)  # 确保下边界不超过图像高度
            crops.append(frame[crop_t:crop_b, crop_l:crop_r])  # 裁剪图像区域
            if instance_masks is not None:
                masks.append(instance_masks[i][crop_t:crop_b, crop_l:crop_r])  # 裁剪掩码区域

        return crops, masks  # 返回裁剪图像和掩码

    @staticmethod
    def crop_poly_pad_black(frame, polygons, bounding_rects):
        """
        裁剪多边形区域并用黑色填充背景
        """
        masked_polys = []  # 初始化裁剪列表
        im_height, im_width = frame.shape[:2]  # 获取图像高度和宽度
        for polygon, bounding_rect in zip(polygons, bounding_rects):  # 遍历每个多边形和对应的边界矩形
            mask = np.zeros(frame.shape, dtype=np.uint8)  # 创建全零掩码
            polygon_mask = np.array([polygon]).astype(int)  # 转换多边形点为整数
            cv2.fillPoly(mask, polygon_mask, color=(255, 255, 255))  # 填充多边形区域

            # 应用掩码
            masked_image = cv2.bitwise_and(frame, mask)  # 使用掩码进行位运算

            # 裁剪掩码后的图像
            x, y, w, h = bounding_rect  # 获取边界矩形
            crop_l = max(0, x)  # 确保左边界不小于0
            crop_r = min(im_width, x + w)  # 确保右边界不超过图像宽度
            crop_t = max(0, y)  # 确保上边界不小于0
            crop_b = min(im_height, y + h)  # 确保下边界不超过图像高度
            cropped = masked_image[crop_t:crop_b, crop_l:crop_r].copy()  # 裁剪图像区域
            masked_polys.append(np.array(cropped))  # 添加到列表中
        return masked_polys  # 返回裁剪后的多边形图像

    def delete_all_tracks(self):
        self.tracker.delete_all_tracks()  # 删除所有跟踪轨迹

    def get_detections(self):
        return [track.to_detection() for track in self.tracks]