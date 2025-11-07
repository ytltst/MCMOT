<script setup>
import * as Cesium from 'cesium';
import "./Widgets/widgets.css";
import {onMounted} from "vue";
import mqtt from 'mqtt'


// root
window.CESIUM_BASE_URL = "/";
// token
Cesium.Ion.defaultAccessToken = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJqdGkiOiI4ZjY3MzZlNi04NzQ4LTQxNzMtOWI0MC03ZTFmNmEzZWI3ODUiLCJpZCI6MzM5MDU5LCJpYXQiOjE3NTcyMTQ5NTZ9.NoU6aK3avD4ynrBqhlXTPbv7LTjWhcLg770CRVp1KaY";
// 默认视角
Cesium.Camera.DEFAULT_VIEW_RECTANGLE = Cesium.Rectangle.fromDegrees(89.5, 20.4, 110.4, 61.2);
// 指定相机视角为上海罗泾港
var position = Cesium.Cartesian3.fromDegrees(121.3884, 31.4787, 300);

// 创建响应式引用
// 中心点生命周期
let hideTimer = null;
let MQTTclient = null;
let cartesian_list = {};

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

  // 连接EMQX
  try {
    // 检查是否已经连接
    if (MQTTclient && MQTTclient.connected) {
      console.log('MQTT 已经连接')
      return
    }
    console.log('开始连接 EMQX')

    // 创建客户端实例
    MQTTclient = mqtt.connect('ws://localhost:8083/mqtt', {
      username: 'lmf',
      password: 'lmf',
      reconnectPeriod: 1000, // 自动重连间隔
      connectTimeout: 30 * 1000, // 连接超时时间
    })

    // 连接成功回调
    MQTTclient.on('connect', () => {
      console.log('已成功连接到 EMQX')
      // 订阅主题
      MQTTclient.subscribe('Adjust/view_adjust', (err) => {
        if (err) {
          console.error('订阅主题失败:', err)
        } else {
          console.log('成功订阅主题: Adjust/view_adjust')
        }
      })
    })

    // 接收消息回调
    MQTTclient.on('message', (topic, message) => {
      console.log(`收到消息 - 主题: ${topic}, 内容: ${message.toString()}`)

      try {
        // 解析JSON消息
        const msgData = JSON.parse(message.toString());
        const order = msgData.order;
        const info = msgData.info;

        switch(order) {
          case 'camera_lookDown':
            camera_lookDown(viewer);
            capture_send_image(viewer, MQTTclient);
            break;
          case 'camera_lookUp':
            camera_lookUp(viewer);
            capture_send_image(viewer, MQTTclient);
            break;
          case 'camera_lookLeft':
            camera_lookLeft(viewer);
            capture_send_image(viewer, MQTTclient);
            break;
          case 'camera_lookRight':
            camera_lookRight(viewer);
            capture_send_image(viewer, MQTTclient);
            break;
          case 'camera_moveDown':
            camera_moveDown(viewer);
            capture_send_image(viewer, MQTTclient);
            break;
          case 'camera_moveUp':
            camera_moveUp(viewer);
            capture_send_image(viewer, MQTTclient);
            break;
          case 'camera_moveLeft':
            camera_moveLeft(viewer);
            capture_send_image(viewer, MQTTclient);
            break;
          case 'camera_moveRight':
            camera_moveRight(viewer);
            capture_send_image(viewer, MQTTclient);
            break;
          case 'camera_moveForward':
            camera_moveForward(viewer);
            capture_send_image(viewer, MQTTclient);
            break;
          case 'camera_moveBackward':
            camera_moveBackward(viewer);
            capture_send_image(viewer, MQTTclient);
            break;
          case 'Update_Truck_Coords':
            if (info) {
              const xRatio = Number(info[0]);
              const yRatio = Number(info[1]);
              truck.position =  new Cesium.ConstantPositionProperty(Cartesian_From_Ratio(xRatio, yRatio, cartesian_list));
            } else {
              console.warn('Update_Truck_Coords指令缺少有效的info参数');
            }
            break;
          default:
            console.log(`未知指令: ${order}`);
        }
      } catch (error) {
        console.error('消息解析错误:', error);
      }
    });

    // 错误处理
    MQTTclient.on('error', (err) => {
      console.error('MQTT 连接错误:', err)
    })

    // 连接关闭处理
    MQTTclient.on('close', () => {
      console.log('MQTT 连接已关闭')
    })

    // 重连事件
    MQTTclient.on('reconnect', () => {
      console.log('MQTT 正在重连...')
    })
  } catch (error) {
    console.error('MQTT 连接异常:', error)
  }

  const initialPosition = Cesium.Cartesian3.fromDegrees(121.3884, 31.4787, 0);
  const initialHeading = Cesium.Math.toRadians(200); // 初始朝向正北
  const initialHpr = new Cesium.HeadingPitchRoll(initialHeading, 0, 0);
  const initialOrientation = Cesium.Transforms.headingPitchRollQuaternion(initialPosition, initialHpr);
  // 创建卡车实体
  const truck = viewer.entities.add({
    name: 'truck',
    position: initialPosition,
    orientation: initialOrientation,
    model: {
      uri: '/Model/truck_yes.glb',
      minimumPixelSize: 0.5,
      silhouetteSize: 1,
      silhouetteColor: Cesium.Color.RED,
      distanceDisplayCondition: new Cesium.DistanceDisplayCondition(0, 4000),
    }
  });

  // 创建摄像头实体
  const camera = viewer.entities.add({
    name: 'camera',
    position: Cesium.Cartesian3.fromDegrees(121.3884, 31.4787, 30),
    cameraClick: true,
    model: {
      uri: '/Model/camera.glb',
      minimumPixelSize: 0.5,
      silhouetteSize: 1,
      silhouetteColor: Cesium.Color.RED,
      distanceDisplayCondition: new Cesium.DistanceDisplayCondition(0, 4000),
    }
  });

  // 创建中心点标记实体
  const centerPointEntity = viewer.entities.add({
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

  // 在中心点显示过程中 监听视角变动 更新中心点坐标
  viewer.camera.moveEnd.addEventListener(()=>{
    if(hideTimer){
      Update_CenterPoint_Coords(viewer,centerPointEntity)
    }
  });

  // 整体监听区域
  document.addEventListener('keydown', (e)=>{
    // 控制视角至罗泾港口setView flyTo
    switch(e.key.toLowerCase()) {
      case 'm': // 回到主视角setView flyTo
        viewer.camera.setView({
          destination: position,
          orientation: {
            heading: Cesium.Math.toRadians(0),
            pitch: Cesium.Math.toRadians(-90),
            roll: 0
          }
        });
        break;
      case 'z': // 显示中心点坐标5秒 zhongxin
        Show_CenterPoint_For5s(viewer,centerPointEntity);
        break;
      case 't': // 更改卡车模型位置 truck
        Update_Truck_Coords(viewer,truck);
        break;
      case 'c': // 更改摄像头模型位置 camera
        Update_Camera_Coords(viewer,camera);
        break;
      case 'w':
        capture_send_image(viewer)
        break;
    }
  });

  // 监听相机实例的相机跟踪按钮
  viewer.infoBox.viewModel.cameraClicked.addEventListener(function(infoBoxViewModel) {
    // 判断是不是相机实例
    if (viewer.selectedEntity.name === 'camera') {
      // 如果当前没有跟踪相机实体
      if (infoBoxViewModel.isCameraTracking === false) {
        viewer.trackedEntity = viewer.selectedEntity;
        setTimeout(()=>{
          viewer.selectedEntity.show = false;
        }, 3000);
        console.log("开始跟踪camera，隐藏实体");
      }
    }
  });

  viewer.infoBox.viewModel.closeClicked.addEventListener(function(infoBoxViewModel) {
    // 判断是不是相机实例
    if (viewer.trackedEntity.name === 'camera') {
      const cameraPosition = viewer.camera.position.clone();
      const heading = viewer.camera.heading;
      const pitch = viewer.camera.pitch;
      const roll = viewer.camera.roll;

      console.log('相机位置和姿态:');
      console.log('位置:', cameraPosition);
      console.log('航向角(heading):', heading);
      console.log('俯仰角(pitch):', pitch);
      console.log('翻滚角(roll):', roll);

      // 计算画面五个关键点的位置：左上、左下、右上、右下、中心
      const width = viewer.container.clientWidth;
      const height = viewer.container.clientHeight;

      const positions = {
        topLeft: new Cesium.Cartesian2(0, 0),
        bottomLeft: new Cesium.Cartesian2(0, height),
        topRight: new Cesium.Cartesian2(width, 0),
        bottomRight: new Cesium.Cartesian2(width, height),
        center: new Cesium.Cartesian2(width/2, height/2)
      };

      // 为每个位置计算射线和地球交点
      for (const [key, screenPos] of Object.entries(positions)) {
        const pickRay = viewer.camera.getPickRay(screenPos);
        cartesian_list[key] = viewer.scene.globe.pick(pickRay, viewer.scene);
      }

      // 输出结果到控制台
      console.log('五个位置的笛卡尔坐标:');
      for (const [key, cartesian] of Object.entries(cartesian_list)) {
        console.log(`${key}:`, cartesian);
      }

      viewer.trackedEntity.show = true;
      viewer.trackedEntity = null;
    }
  });
});


// 功能函数区域
// 调整卡车位置函数
function Cartesian_From_Ratio(xRatio, yRatio, cartesian_list) {
  /**
   * 根据屏幕比例位置计算笛卡尔坐标
   * @param {number} xRatio - 从左至右位置的比例 (0-1)
   * @param {number} yRatio - 从上到下位置的比例 (0-1)
   * @param {Object} cartesian_list - 包含五个关键点笛卡尔坐标的对象
   * @returns {Cesium.Cartesian3} 计算出的笛卡尔坐标
   */
  // 检查必要的关键点是否存在
  if (!cartesian_list.topLeft || !cartesian_list.topRight ||
      !cartesian_list.bottomLeft || !cartesian_list.bottomRight) {
    console.warn('缺少必要的关键点坐标');
    return undefined;
  }

  // 使用双线性插值计算目标位置的笛卡尔坐标
  // 首先计算上下两边的插值点
  const topInterpolated = Cesium.Cartesian3.lerp(
      cartesian_list.topLeft,
      cartesian_list.topRight,
      xRatio,
      new Cesium.Cartesian3()
  );

  const bottomInterpolated = Cesium.Cartesian3.lerp(
      cartesian_list.bottomLeft,
      cartesian_list.bottomRight,
      xRatio,
      new Cesium.Cartesian3()
  );

  // 然后在垂直方向上进行插值
  const result = Cesium.Cartesian3.lerp(
      topInterpolated,
      bottomInterpolated,
      yRatio,
      new Cesium.Cartesian3()
  );
  return result;
}

// 相机移动函数
function camera_moveForward(viewer) {
  viewer.camera.moveForward(5);
}
function camera_moveBackward(viewer) {
  viewer.camera.moveBackward(5);
}
function camera_moveDown(viewer) {
  viewer.camera.moveDown(5);
}
function camera_moveUp(viewer) {
  viewer.camera.moveUp(5);
}
function camera_moveLeft(viewer) {
  viewer.camera.moveLeft(5);
}
function camera_moveRight(viewer) {
  viewer.camera.moveRight(5);
}



// 相机视角移动函数
function camera_lookUp(viewer) {
  viewer.camera.lookUp(0.01)
}
function camera_lookDown(viewer) {
  viewer.camera.lookDown(0.01)
}
function camera_lookLeft(viewer) {
  viewer.camera.lookLeft(0.01)
}
function camera_lookRight(viewer) {
  viewer.camera.lookRight(0.01)
}


function capture_send_image(viewer, MQTTclient) {
  try {
    // 等待场景完全渲染
    viewer.scene.render();
    // 使用requestAnimationFrame确保渲染完成
    requestAnimationFrame(() => {
      const canvas = viewer.scene.canvas;
      const dataUrl = canvas.toDataURL('image/jpeg', 0.5);
      // // 创建下载链接
      // const downloadLink = document.createElement('a');
      // downloadLink.href = dataUrl;
      // downloadLink.download = `cesium-screenshot-${new Date().toISOString().slice(0, 10)}.jpg`;
      // document.body.appendChild(downloadLink);
      // downloadLink.click();
      // document.body.removeChild(downloadLink);

      // 发送图像数据到MQTT
      if (MQTTclient && MQTTclient.connected) {
        const imageData = dataUrl.split(',')[1];
        // 封装json
        const message = {
          image: imageData,
          timestamp: new Date().toISOString(),
        };
        MQTTclient.publish('Adjust/view_send', JSON.stringify(message), (err) => {
          if (err) {
            console.error('图像发送失败:', err);
          } else {
            console.log('图像发送成功');
          }
        });
      } else {
        console.warn('MQTT未连接，无法发送图像');
      }
    });
  } catch (error) {
    console.error('图像捕获或发送失败:', error);
  }
}

// 更换摄像机位置
function Update_Camera_Coords(viewer,camera){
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
    // 获取摄像机当前位置的高度
    const cameraCurrentPosition = camera.position.getValue();
    // 将当前位置转换为地理坐标以获取高度
    const cameraCartographic = Cesium.Cartographic.fromCartesian(cameraCurrentPosition);
    const originalHeight = cameraCartographic.height;
    // 将点击位置转换为地理坐标
    const clickCartographic = Cesium.Cartographic.fromCartesian(cartesian);
    clickCartographic.height = originalHeight;
    // 转换回笛卡尔坐标
    const newcameraPosition = Cesium.Cartesian3.fromRadians(
        clickCartographic.longitude,
        clickCartographic.latitude,
        clickCartographic.height
    );
    // 更新摄像机位置
    camera.position.setValue(newcameraPosition);
  } else {
    console.log('无法确定点击位置');
  }
}


// 更换卡车位置
function Update_Truck_Coords(viewer,truck){
  // 获取屏幕中心位置
  // 只需要找到容器的长宽即可
  const center = new Cesium.Cartesian2(
      viewer.container.clientWidth/3,
      viewer.container.clientHeight/3
  );

  // 将屏幕坐标转换为笛卡尔坐标
  // getPickRay: 从相机发出一条射线，穿过指定的屏幕坐标点
  // globe.pick: 在地球上找到射线与地球表面的交点，返回笛卡尔坐标
  const pickRay = viewer.camera.getPickRay(center);
  const cartesian = viewer.scene.globe.pick(pickRay, viewer.scene);
  if (cartesian) {
    truck.position = cartesian;
  } else {
    console.log('无法确定点击位置');
  }
}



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

</style>
