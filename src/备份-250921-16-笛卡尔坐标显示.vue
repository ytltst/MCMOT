<script setup>
import * as Cesium from 'cesium';
import "./Widgets/widgets.css";
import {onMounted} from "vue";
// root
window.CESIUM_BASE_URL = "/";
// token
Cesium.Ion.defaultAccessToken = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJqdGkiOiI4ZjY3MzZlNi04NzQ4LTQxNzMtOWI0MC03ZTFmNmEzZWI3ODUiLCJpZCI6MzM5MDU5LCJpYXQiOjE3NTcyMTQ5NTZ9.NoU6aK3avD4ynrBqhlXTPbv7LTjWhcLg770CRVp1KaY";
// 默认视角
Cesium.Camera.DEFAULT_VIEW_RECTANGLE = Cesium.Rectangle.fromDegrees(89.5, 20.4, 110.4, 61.2);
// 指定相机视角为上海罗泾港
var position = Cesium.Cartesian3.fromDegrees(121.3884, 31.4787, 2000);

// 创建响应式引用
let centerPointEntity = null;
let hideTimer = null;

onMounted(async () => {
  var viewer = new Cesium.Viewer('cesiumContainer', {
    // 是否显示信息窗口
    infoBox: true,
    // 查询搜索地点
    geocoder: false,
    // 恢复主视角
    homeButton: true,
    // 2/3D视图切换
    sceneModePicker: true,
    // 更换地图种类
    baseLayerPicker: true,
    // 操作帮助
    navigationHelpButton: false,
    // 时间主控制
    animation: false,
    // 时间线控制
    timeline: false,
    // 全屏显示
    fullscreenButton: false,
  });

  // 版权信息和数据归属隐藏
  viewer.cesiumWidget.creditContainer.style.display = 'none';

  // 添加高德影像图
  const atLayer = new Cesium.UrlTemplateImageryProvider({
    url: "https://webst02.is.autonavi.com/appmaptile?style=6&x={x}&y={y}&z={z}",
    minimumLevel: 3,
    maximumLevel: 18
  })
  viewer.imageryLayers.addImageryProvider(atLayer);

  // 创建中心点标记实体
  centerPointEntity = viewer.entities.add({
    name: '中心点',
    position: null,
    point: {
      pixelSize: 10,
      color: Cesium.Color.RED,
      outlineColor: Cesium.Color.WHITE,
      outlineWidth: 2
    },
    label: {
      text: '中心点',
      font: '14px',
      fillColor: Cesium.Color.WHITE,
      outlineColor: Cesium.Color.BLACK,
      outlineWidth: 2,
      style: Cesium.LabelStyle.FILL_AND_OUTLINE,
      verticalOrigin: Cesium.VerticalOrigin.BOTTOM,
      pixelOffset: new Cesium.Cartesian2(0, -15)
    }
  });

  viewer.camera.moveEnd.addEventListener(()=>{
    if(hideTimer){
      Update_CenterPoint_Coords(viewer,centerPointEntity)
    }
  });

  // 控制视角至罗泾港口setView flyTo
  document.addEventListener('keydown', (e)=>{
    switch(e.key.toLowerCase()) {
      case 'm': // 回到主视角
        viewer.camera.flyTo({
          destination: position,
          orientation: {
            heading: Cesium.Math.toRadians(0),
            pitch: Cesium.Math.toRadians(-90),
            roll: 0
          }
        });
        break;
      case 'u': // 显示中心点坐标5秒
        Show_CenterPoint_For5s(viewer,centerPointEntity);
        break;
    }
  });
});

// 功能函数区域

// 更新中心点坐标
function Update_CenterPoint_Coords(viewer,centerPointEntity){
  // 获取屏幕中心位置
  // 只需要找到容器的长宽即可
  const center = new Cesium.Cartesian2(
      viewer.container.clientWidth/2,
      viewer.container.clientHeight/2
  );

  // 将屏幕坐标转换为笛卡尔坐标
  // getPickRay: 从相机发出一条射线，穿过指定的屏幕坐标点
  // globe.pick: 在地球上找到射线与地球表面的交点，返回笛卡尔坐标
  const pickRay = viewer.camera.getPickRay(center);
  const cartesian = viewer.scene.globe.pick(pickRay, viewer.scene);
  if (cartesian) {
    centerPointEntity.position = cartesian;
    // 更新标签文本
    centerPointEntity.label.text = `中心点\n${cartesian.toString()}`;
  }
}

// 显示中心点坐标5s
function Show_CenterPoint_For5s(viewer,centerPointEntity){
  // 清除之前的定时器
  if (hideTimer) {
    clearTimeout(hideTimer);
    hideTimer = null;
  }
  Update_CenterPoint_Coords(viewer,centerPointEntity);
  // 5秒后隐藏
  hideTimer = setTimeout(() => {
    centerPointEntity.position=null;
    hideTimer = null;
  }, 5000);
}
</script>

<template>
  <div id="cesiumContainer" ref="cesiumContainer">

  </div>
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

/* 可以通过CSS类来控制显示/隐藏 */
#coordsDisplay {
  display: none;
}
</style>
