<script setup>
//yarn build;yarn dev;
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
var position = Cesium.Cartesian3.fromDegrees(121.3884, 31.4787, 2000);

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

  // // 添加地形数据
  // viewer.terrainProvider = await Cesium.createWorldTerrainAsync({requestVertexNormals: true});
  // // 增加地形夸张度使地形更明显
  // viewer.scene.terrainExaggeration = 2.0;

  // // 腾讯地图
  // const tencentLabelLayer = viewer.imageryLayers.addImageryProvider(new Cesium.UrlTemplateImageryProvider({
  //   url: "https://p2.map.gtimg.com/sateTiles/{z}/{sx}/{sy}/{x}_{reverseY}.jpg?version=400",
  //   customTags: {
  //     sx: function(imageryProvider, x, y, level) {
  //       return x >> 4;
  //     },
  //     sy: function(imageryProvider, x, y, level) {
  //       return ((1 << level) - y) >> 4
  //     }
  //   }
  //   // 影像图
  //   // url: "https://p2.map.gtimg.com/sateTiles/{z}/{sx}/{sy}/{x}_{reverseY}.jpg?version=400",
  //   // 矢量图
  //   // url: "https://rt3.map.gtimg.com/tile?z={z}&x={x}&y={reverseY}&styleid=1&version=297",
  //   // 黑色风格
  //   // url: "https://rt3.map.gtimg.com/tile?z={z}&x={x}&y={reverseY}&styleid=4&scene=0",
  //   // 注记图1
  //   // url: "https://rt3.map.gtimg.com/tile?z={z}&x={x}&y={reverseY}&styleid=3&scene=0",
  //   // 注记图2
  //   // url: "https://rt3.map.gtimg.com/tile?z={z}&x={x}&y={reverseY}&styleid=2&version=297",
  // }))

  // // 高德矢量地图
  // const gaodeLabelLayer = viewer.imageryLayers.addImageryProvider(new Cesium.UrlTemplateImageryProvider({
  //   url: "http://webrd02.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={x}&y={y}&z={z}",
  //   minimumLevel: 3,
  //   maximumLevel: 18
  // }))
  // tencentLabelLayer.alpha = 0.5;
  // gaodeLabelLayer.alpha = 0.5;

  // 添加高德影像图
  const atLayer = new Cesium.UrlTemplateImageryProvider({
    url: "https://webst02.is.autonavi.com/appmaptile?style=6&x={x}&y={y}&z={z}",
    minimumLevel: 3,
    maximumLevel: 18
  })
  viewer.imageryLayers.addImageryProvider(atLayer);

  // 版权信息和数据归属隐藏
  viewer.cesiumWidget.creditContainer.style.display = 'none';


  // 指定相机默认视角为中国地图setView
  document.addEventListener('keydown', function (e) {
    if (e.key === "m") {
      viewer.camera.flyTo({
        destination: position,
        orientation: {
          heading: Cesium.Math.toRadians(0),
          pitch: Cesium.Math.toRadians(-90),
          roll: 0
        }
      });
    }
  })

  // 创建轨迹实体
  const trackPositions = [];
  let trackEntity;
  let currentPosition = { lon: 121.3884, lat: 31.4787, height: 5 };

  // 创建卡车实体
  const truck = viewer.entities.add({
    name: 'truck',
    position: Cesium.Cartesian3.fromDegrees(currentPosition.lon, currentPosition.lat, currentPosition.height),
    model: {
      uri: './public/Model/truck_yes.glb',
      minimumPixelSize: 0.5,
      silhouetteSize: 1,
      silhouetteColor: Cesium.Color.RED,
      distanceDisplayCondition: new Cesium.DistanceDisplayCondition(0, 4000),
    }
  });

  // 创建轨迹线实体
  function createTrackEntity() {
    if (trackEntity) {
      viewer.entities.remove(trackEntity);
    }
    trackEntity = viewer.entities.add({
      name: 'truckTrack',
      polyline: {
        positions: trackPositions,
        width: 3,
        material: new Cesium.PolylineGlowMaterialProperty({
          glowPower: 0.1,
          color: Cesium.Color.YELLOW
        })
      }
    });
  }

  // 移动卡车的函数
  function moveTruck(lon, lat, height = 5) {
    const position = Cesium.Cartesian3.fromDegrees(lon, lat, height);
    // 更新卡车位置
    truck.position.setValue(position);
    // 更新当前位置记录
    currentPosition = { lon, lat, height };
    // 记录轨迹点
    trackPositions.push(position);
    // 每当有新点时更新轨迹线
    if (trackPositions.length > 1) {
      createTrackEntity();
    }

    console.log(`卡车已移动到: 经度=${lon}, 纬度=${lat}, 高度=${height}`);
  }

  // 清除轨迹函数
  function clearTrack() {
    trackPositions.length = 0;
    if (trackEntity) {
      viewer.entities.remove(trackEntity);
      trackEntity = undefined;
    }
    console.log("轨迹已清除");
  }

  // 键盘控制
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
    }
  });

});
</script>

<template>
  <div id="cesiumContainer" ref="cesiumContainer"></div>
</template>


<style>* {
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