"""Network definition shared by the training script and the Flask app."""
import torch.nn as nn
from torchvision import models as tvm

ARCHS = ("resnet18", "resnet50", "efficientnet_b0", "mobilenet_v3_large")


def build_model(arch: str, num_classes: int, pretrained: bool = False):
    if arch not in ARCHS:
        raise ValueError(f"Unknown architecture {arch}. Choose from {ARCHS}")
    weights = "DEFAULT" if pretrained else None
    try:
        net = getattr(tvm, arch)(weights=weights)
    except Exception as exc:  # no internet for the pretrained download
        print(f"[warn] could not load pretrained weights ({exc}); using random initialisation")
        net = getattr(tvm, arch)(weights=None)
    if arch.startswith("resnet"):
        net.fc = nn.Linear(net.fc.in_features, num_classes)
    else:
        last = net.classifier[-1]
        net.classifier[-1] = nn.Linear(last.in_features, num_classes)
    for m in net.modules():  # in-place ops break gradient-based SHAP
        if hasattr(m, "inplace"):
            m.inplace = False
    return net


def head_parameters(net):
    return net.fc.parameters() if hasattr(net, "fc") else net.classifier[-1].parameters()
