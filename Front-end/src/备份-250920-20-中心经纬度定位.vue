<script setup>//yarn build;yarn dev;
// Assete;ThirdParty;Widgets;Workers move to Public
// Widgets move to src
import * as Cesium from 'cesium';
import "./Widgets/widgets.css";
import { onMounted } from "vue";

// root
window.CESIUM_BASE_URL = "/";

// token
Cesium.Ion.defaultAccessToken = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJqdGkiOiI4ZjY3MzZlNi04NzQ4LTQxNzMtOWI0MC03ZTFmNmEzZWI3ODUiLCJpZCI6MzM5MDU5LCJpYXQiOjE3NTcyMTQ5NTZ9.NoU6aK3avD4ynrBqhlXTPbv7LTjWhcLg770CRVp1KaY";

// 默认视角
Cesium.Camera.DEFAULT_VIEW_RECTANGLE = Cesium.Rectangle.fromDegrees(89.5, 20.4, 110.4, 61.2);

// 指定相机视角为上海罗泾港
var position = Cesium.Cartesian3.fromDegrees(121.5, 31.2, 5000);

// 添加一个变量来存储中心点实体
let centerPointEntity;

onMounted(async () => {
  var viewer = new Cesium.Viewer('cesiumContainer', {
    infoBox: true,
    geocoder: false,
    homeButton: true,
    sceneModePicker: true,
    baseLayerPicker: true,
    navigationHelpButton: false,
    animation: false,
    timeline: false,
    fullscreenButton: false,
  });

  // 创建显示经纬度的元素
  const coordsDisplay = document.createElement('div');
  coordsDisplay.id = 'coordsDisplay';
  coordsDisplay.style.position = 'absolute';
  coordsDisplay.style.top = '10px';
  coordsDisplay.style.left = '10px';
  coordsDisplay.style.backgroundColor = 'rgba(42, 42, 42, 0.8)';
  coordsDisplay.style.color = 'white';
  coordsDisplay.style.padding = '8px';
  coordsDisplay.style.borderRadius = '4px';
  coordsDisplay.style.fontFamily = 'Arial, sans-serif';
  coordsDisplay.style.fontSize = '14px';
  coordsDisplay.style.zIndex = '1000';
  coordsDisplay.style.pointerEvents = 'none';
  coordsDisplay.innerHTML = '中心点坐标: 计算中...';
  document.getElementById('cesiumContainer').appendChild(coordsDisplay);

  // 腾讯地图图层
  const tencentLabelLayer = viewer.imageryLayers.addImageryProvider(new Cesium.UrlTemplateImageryProvider({
    url: "https://p2.map.gtimg.com/sateTiles/{z}/{sx}/{sy}/{x}_{reverseY}.jpg?version=400",
    customTags: {
      sx: function(imageryProvider, x, y, level) {
        return x >> 4;
      },
      sy: function(imageryProvider, x, y, level) {
        return ((1 << level) - y) >> 4
      }
    }
  }));

  // 隐藏版权信息
  viewer.cesiumWidget.creditContainer.style.display = 'none';

  // 设置相机视角为上海罗泾港
  viewer.camera.setView({
    destination: position,
    orientation: {
      heading: Cesium.Math.toRadians(0),
      pitch: Cesium.Math.toRadians(-90),
      roll: 0
    }
  });

  // 创建中心点标记实体
  centerPointEntity = viewer.entities.add({
    name: '中心点',
    position: position,
    point: {
      pixelSize: 10,
      color: Cesium.Color.RED,
      outlineColor: Cesium.Color.WHITE,
      outlineWidth: 2
    },
    label: {
      text: '中心点',
      font: '14px sans-serif',
      fillColor: Cesium.Color.WHITE,
      outlineColor: Cesium.Color.BLACK,
      outlineWidth: 2,
      style: Cesium.LabelStyle.FILL_AND_OUTLINE,
      verticalOrigin: Cesium.VerticalOrigin.BOTTOM,
      pixelOffset: new Cesium.Cartesian2(0, -15)
    }
  });

  // 监听相机移动事件，实时更新中心点坐标
  viewer.camera.moveEnd.addEventListener(() => {
    updateCenterCoordinates(viewer, coordsDisplay);
  });

  // 初始更新
  updateCenterCoordinates(viewer, coordsDisplay);
});

// 更新中心点坐标显示的函数
function updateCenterCoordinates(viewer, displayElement) {
  // 获取屏幕中心点
  const center = new Cesium.Cartesian2(
      viewer.container.clientWidth / 2,
      viewer.container.clientHeight / 2
  );

  // 将屏幕坐标转换为笛卡尔坐标
  // getPickRay: 从相机发出一条射线，穿过指定的屏幕坐标点
  // globe.pick: 在地球上找到射线与地球表面的交点，返回笛卡尔坐标
  const pickRay = viewer.camera.getPickRay(center);
  const cartesian = viewer.scene.globe.pick(pickRay, viewer.scene);

  if (cartesian) {
    // 将笛卡尔坐标转换为地理坐标（弧度）
    const cartographic = Cesium.Cartographic.fromCartesian(cartesian);
    // 转换为度数
    const longitude = Cesium.Math.toDegrees(cartographic.longitude);
    const latitude = Cesium.Math.toDegrees(cartographic.latitude);
    // 显示坐标
    displayElement.innerHTML = `中心点坐标:<br/>经度: ${longitude.toFixed(6)}<br/>纬度: ${latitude.toFixed(6)}`;
    // 更新中心点标记位置
    if (centerPointEntity) {
      centerPointEntity.position = cartesian;
      // 更新标签文本
      centerPointEntity.label.text = `中心点\n${longitude.toFixed(4)}, ${latitude.toFixed(4)}`;
    }
  } else {
    displayElement.innerHTML = '中心点坐标: 无法计算';
  }
}
</script>

<template>
  <div id="cesiumContainer" ref="cesiumContainer"></div>
</template>

<style>
* {
  margin: 0;
  padding: 0;
}

html, body {
  width: 100%;
  height: 100%;
  overflow: hidden;
}

#cesiumContainer {
  width: 100vw;
  height: 100vh;
  position: absolute;
  top: 0;
  left: 0;
}
</style>
