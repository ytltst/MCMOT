from __future__ import absolute_import  # 导入绝对导入功能，确保模块导入的正确性
from datetime import datetime  # 从datetime模块导入datetime类，用于处理日期和时间
import numpy as np  # 导入NumPy库，用于数值计算
from . import kalman_filter  # 从当前包导入kalman_filter模块
from . import linear_assignment  # 从当前包导入linear_assignment模块
from . import iou_matching  # 从当前包导入iou_matching模块
from .track import Track  # 从当前包的track模块导入Track类


class Tracker:
    """
    这是一个多目标跟踪器。

    参数
    ----------
    metric : nn_matching.NearestNeighborDistanceMetric
        用于测量与轨迹关联的距离度量。
    max_age : int
        轨迹在被删除前允许的最大未匹配帧数。
    n_init : int
        轨迹被确认前需要连续检测的帧数。如果在前 `n_init` 帧内有一帧未匹配，则轨迹状态设为 `Deleted`。
    today: Optional[datetime.date]
            提供今天的日期，用于轨迹命名

    属性
    ----------
    metric : nn_matching.NearestNeighborDistanceMetric
        用于测量与轨迹关联的距离度量。
    max_age : int
        轨迹在被删除前允许的最大未匹配帧数。
    n_init : int
        轨迹在初始化阶段保持的帧数。
    kf : kalman_filter.KalmanFilter
        卡尔曼滤波器，用于在图像空间中过滤目标轨迹。
    tracks : List[Track]
        当前时间步活跃的轨迹列表。
    gating_only_position : Optional[bool]
        在门控过程中，仅比较状态分布的 x, y 位置。如果为True，则仅考虑位置；否则，还会考虑纵横比和高度。默认为False。
    """

    def __init__(
        self,
        metric,  # 距离度量对象
        max_iou_distance=0.7,  # 最大IoU距离阈值
        max_age=30,  # 最大年龄，超过该值的轨迹将被删除
        n_init=3,  # 初始化阶段需要连续检测的帧数
        override_track_class=None,  # 是否覆盖默认的 Track 类
        today=None,  # 今天的日期
        gating_only_position=False,  # 是否仅在位置上进行门控
    ):
        self.today = today  # 设置今天的日期
        self.metric = metric  # 设置距离度量
        self.max_iou_distance = max_iou_distance  # 设置最大IoU距离阈值
        self.max_age = max_age  # 设置最大年龄
        self.n_init = n_init  # 设置初始化阶段的帧数
        self.gating_only_position = gating_only_position  # 设置是否仅在位置上进行门控

        self.kf = kalman_filter.KalmanFilter()  # 初始化卡尔曼滤波器
        self.tracks = []  # 初始化轨迹列表
        self.del_tracks_ids = []  # 初始化要删除的轨迹ID列表
        self._next_id = 1  # 初始化下一个轨迹ID
        if override_track_class:  # 如果提供了覆盖的轨迹类
            self.track_class = override_track_class  # 使用覆盖的轨迹类
        else:
            self.track_class = Track  # 否则使用默认的Track类

    def predict(self):
        """预测轨迹状态分布向前一个时间步。

        这个函数应该在每个时间步调用一次，更新所有轨迹的预测位置，然后再调用 `update`。
        """
        for track in self.tracks:  # 遍历所有活跃轨迹
            track.predict(self.kf)  # 使用卡尔曼滤波器预测轨迹的下一个状态

    def update(self, detections, today=None):
        """执行测量更新和轨迹管理。

        参数
        ----------
        detections : List[deep_sort.detection.Detection]
            当前时间步的检测结果列表。
        today: Optional[datetime.date]
            提供今天的日期，用于轨迹命名
        """
        if self.today:  # 如果设置了今天的日期
            if today is None:
                today = datetime.now().date()  # 获取当前日期
            # 检查是否是新的一天，如果是，则重置轨迹ID
            if today != self.today:
                self.today = today  # 更新今天的日期
                self._next_id = 1  # 重置下一个轨迹ID

        # 运行匹配级联
        matches, unmatched_tracks, unmatched_detections = self._match(detections)

        # 更新轨迹集
        for track_idx, detection_idx in matches:  # 遍历匹配的轨迹和检测
            self.tracks[track_idx].update(self.kf, detections[detection_idx])  # 更新轨迹状态和特征
        for track_idx in unmatched_tracks:  # 遍历未匹配的轨迹
            self.tracks[track_idx].mark_missed()  # 标记轨迹为未匹配
        for detection_idx in unmatched_detections:  # 遍历未匹配的检测
            self._initiate_track(detections[detection_idx])  # 初始化新的轨迹
        new_tracks = []  # 初始化新的轨迹列表
        self.del_tracks_ids = []  # 重置要删除的轨迹ID列表
        for t in self.tracks:  # 遍历所有轨迹
            if not t.is_deleted():  # 如果轨迹未被删除
                new_tracks.append(t)  # 保留轨迹
            else:
                self.del_tracks_ids.append(t.track_id)  # 记录要删除的轨迹ID
        self.tracks = new_tracks  # 更新轨迹列表
        # self.tracks = [t for t in self.tracks if not t.is_deleted()]  # 另一种过滤已删除轨迹的方法

        # 更新距离度量
        active_targets = [t.track_id for t in self.tracks if t.is_confirmed()]  # 获取所有确认的活跃目标ID
        features, targets = [], []  # 初始化特征和目标ID列表
        for track in self.tracks:  # 遍历所有轨迹
            if not track.is_confirmed():  # 如果轨迹未被确认
                continue  # 跳过
            features += track.features  # 添加轨迹的特征
            targets += [track.track_id for _ in track.features]  # 添加对应的目标ID
            track.features = [track.features[-1]]  # 保留最新的特征
        self.metric.partial_fit(
            np.asarray(features), np.asarray(targets), active_targets  # 更新距离度量
        )

    def _match(self, detections):
        def gated_metric(tracks, dets, track_indices, detection_indices):
            features = np.array([dets[i].feature for i in detection_indices])  # 获取检测的特征
            targets = np.array([tracks[i].track_id for i in track_indices])  # 获取轨迹的ID
            cost_matrix = self.metric.distance(features, targets)  # 计算特征距离矩阵
            cost_matrix = linear_assignment.gate_cost_matrix(
                self.kf, cost_matrix, tracks, dets, track_indices, detection_indices, only_position=self.gating_only_position
            )  # 通过门控过滤成本矩阵
            return cost_matrix  # 返回过滤后的成本矩阵

        # 将轨迹集分为已确认和未确认的轨迹
        confirmed_tracks = [i for i, t in enumerate(self.tracks) if t.is_confirmed()]  # 获取已确认轨迹的索引
        unconfirmed_tracks = [
            i for i, t in enumerate(self.tracks) if not t.is_confirmed()  # 获取未确认轨迹的索引
        ]

        # 使用外观特征关联已确认轨迹
        (
            matches_a,
            unmatched_tracks_a,
            unmatched_detections,
        ) = linear_assignment.matching_cascade(
            gated_metric,  # 使用门控的度量函数
            self.metric.matching_threshold,  # 匹配阈值
            self.max_age,  # 最大年龄
            self.tracks,  # 当前轨迹列表
            detections,  # 当前检测列表
            confirmed_tracks,  # 已确认轨迹的索引
        )

        # 使用IOU关联剩余的轨迹和未确认的轨迹
        iou_track_candidates = unconfirmed_tracks + [
            k for k in unmatched_tracks_a if self.tracks[k].time_since_update == 1  # 选择最近未更新的轨迹
        ]
        unmatched_tracks_a = [
            k for k in unmatched_tracks_a if self.tracks[k].time_since_update != 1  # 过滤掉刚刚更新的轨迹
        ]
        (
            matches_b,
            unmatched_tracks_b,
            unmatched_detections,
        ) = linear_assignment.min_cost_matching(
            iou_matching.iou_cost,  # 使用IOU成本函数
            self.max_iou_distance,  # 最大IOU距离
            self.tracks,  # 当前轨迹列表
            detections,  # 当前检测列表
            iou_track_candidates,  # IOU轨迹候选列表
            unmatched_detections,  # 未匹配的检测索引
        )

        matches = matches_a + matches_b  # 合并所有匹配结果
        unmatched_tracks = list(set(unmatched_tracks_a + unmatched_tracks_b))  # 合并所有未匹配的轨迹
        return matches, unmatched_tracks, unmatched_detections  # 返回匹配结果

    def _initiate_track(self, detection):
        mean, covariance = self.kf.initiate(detection.to_xyah())  # 使用卡尔曼滤波器初始化轨迹的均值和协方差

        if self.today:  # 如果设置了今天的日期
            track_id = "{}_{}".format(self.today, self._next_id)  # 生成带有日期的轨迹ID
        else:
            track_id = "{}".format(self._next_id)  # 生成不带日期的轨迹ID
        self.tracks.append(
            self.track_class(
                mean,  # 初始化轨迹的均值
                covariance,  # 初始化轨迹的协方差
                track_id,  # 设置轨迹ID
                self.n_init,  # 设置初始化帧数
                self.max_age,  # 设置最大年龄
                # mean, covariance, self._next_id, self.n_init, self.max_age,
                feature=detection.feature,  # 设置检测特征
                original_ltwh=detection.get_ltwh(),  # 设置检测框
                det_class=detection.class_name,  # 设置检测类别
                det_conf=detection.confidence,  # 设置检测置信度
                instance_mask=detection.instance_mask,  # 设置实例掩码
                others=detection.others,  # 设置其他检测信息
            )
        )
        self._next_id += 1  # 更新下一个轨迹ID

    def delete_all_tracks(self):
        self.tracks = []  # 清空所有轨迹
        self._next_id = 1  # 重置下一个轨迹ID
