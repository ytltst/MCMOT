# -*- coding: utf-8 -*-

import torch
from torch import nn

from .backbones.resnet import ResNet, Bottleneck


class Baseline(nn.Module):
    in_planes = 2048

    def __init__(
        self,
        num_classes=47,
        last_stride=1,
        neck="bnneck",
        neck_feat="after",
    ):
        super(Baseline, self).__init__()

        self.base = ResNet(
            last_stride=last_stride,
            block=Bottleneck,
            layers=[3, 4, 6, 3],
        )

        self.gap = nn.AdaptiveAvgPool2d(1)

        self.num_classes = num_classes
        self.neck = neck
        self.neck_feat = neck_feat

        if self.neck == "no":
            self.classifier = nn.Linear(self.in_planes, self.num_classes)

        elif self.neck == "bnneck":
            self.bottleneck = nn.BatchNorm1d(self.in_planes)
            self.bottleneck.bias.requires_grad_(False)

            self.classifier = nn.Linear(
                self.in_planes,
                self.num_classes,
                bias=False,
            )

        else:
            raise ValueError(f"Unsupported neck type: {self.neck}")

    def forward(self, x):
        global_feat = self.gap(self.base(x))
        global_feat = global_feat.view(global_feat.shape[0], -1)

        if self.neck == "no":
            feat = global_feat
        elif self.neck == "bnneck":
            feat = self.bottleneck(global_feat)
        else:
            raise ValueError(f"Unsupported neck type: {self.neck}")

        if self.training:
            cls_score = self.classifier(feat)
            return cls_score, global_feat

        if self.neck_feat == "after":
            return feat

        return global_feat


def build_port_reid_model(num_classes=47):
    model = Baseline(
        num_classes=num_classes,
        last_stride=1,
        neck="bnneck",
        neck_feat="after",
    )
    return model