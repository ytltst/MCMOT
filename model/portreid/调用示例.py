from extract_feature import extract_feature

feature = extract_feature(
    image_path=r"test_images/0007_c002_20260413083723_001.jpg",#改成YOLO识别到的车辆大图路径（任意图片的格式）
    weight_path=r"weights/resnet50_checkpoint_2040.pt",#不要改
)

print(feature.shape)
print(feature)