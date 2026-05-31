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
const position = Cesium.Cartesian3.fromDegrees(121.39128, 31.47405, 300);

// 创建响应式引用
// 中心点生命周期
let hideTimer = null;
let MQTTclient = null;
let drawingMode = false; // 绘制模式状态
let drawingPoints = []; // 存储绘制点的数组
let activePolyline = null; // 当前正在绘制的折线
let drawnPolylines = []; // 存储已完成的折线
let mouseHandler = null;// 添加绘制事件处理器
let currentDrawingColor = Cesium.Color.YELLOW; // 当前绘制颜色
let lastCaptureTime = 0;// 节流控制变量
let MQTTclientNameList = new Set(); // 存储已存在的客户端名
let myHostname = null; // 当前客户端的名字
let trucks = {}; // 存储所有卡车实体，以名字为键

onMounted(async () => {
  const viewer = new Cesium.Viewer('cesiumContainer', {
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

  loadPolylinesFromStorage(viewer);
// 连接EMQX
  try {
    if (MQTTclient && MQTTclient.connected) {
      console.log('MQTT 已经连接')
      return
    }
    console.log('开始连接 EMQX')

    MQTTclient = mqtt.connect('ws://localhost:8083/mqtt', {
      username: 'lmf',
      password: 'lmf',
      reconnectPeriod: 1000,
      connectTimeout: 30 * 1000,
      clean: true, // 清理会话，避免重连后订阅丢失
    })

    // 封装订阅view_adjust的函数（复用）
    const subscribe_Adjust = () => {
      if (!myHostname) {
        console.warn('myHostname未赋值，暂不订阅view_adjust');
        return;
      }
      const targetTopic0 = `${myHostname}/view_adjust`;
      const targetTopic1 = `${myHostname}/truck_adjust`;
      MQTTclient.subscribe(targetTopic0, (err) => {
        if (err) {
          console.error(`订阅${targetTopic0}失败:`, err);
        } else {
          console.log(`成功订阅${targetTopic0}`);
        }
      });
      MQTTclient.subscribe(targetTopic1, (err) => {
        if (err) {
          console.error(`订阅${targetTopic1}失败:`, err);
        } else {
          console.log(`成功订阅${targetTopic1}`);
        }
      });
    };

    MQTTclient.on('connect', () => {
      console.log('已连接到EMQX');

      // 1. 订阅hostname/confirm
      MQTTclient.subscribe('hostname/confirm', (err) => {
        if (err) {
          console.error('订阅hostname/confirm失败:', err);
          return;
        }
        console.log('订阅hostname/confirm成功');

        // 2. 广播初始注册请求
        const initMsg = { myHostname: null };
        MQTTclient.publish('hostname/confirm', JSON.stringify(initMsg), (err) => {
          if (err) console.error('初始消息发布失败:', err);
          else console.log('广播注册请求成功');
        });

        // 3. 抢占hostname
        setTimeout(() => {
          console.log('开始抢占空闲hostname');
          for (let i = 0; i <= 10; i++) {
            const name = `camera${i}`;
            if (!MQTTclientNameList.has(name)) {
              myHostname = name;
              console.log(`已找到空闲的hostname：${name}`);
              break;
            }
          }
          if (!myHostname) {
            myHostname = 'camera0';
            console.warn('所有camera0-10都被占用，默认使用camera0');
          }

          // 4. 广播确认消息
          MQTTclientNameList.add(myHostname);
          const confirmMsg = { myHostname: myHostname };
          MQTTclient.publish('hostname/confirm', JSON.stringify(confirmMsg), (err) => {
            if (err) console.error('确认名字发布失败:', err);
            else console.log(`广播确认名字：${myHostname}`);
          });

          // 5. 订阅view_adjust
          subscribe_Adjust();

          if(myHostname !== 'camera0'){
            move_to_camera_position(viewer,myHostname);
          }
        }, 5000);
      });
    });

    // 统一处理message事件（核心：调整顺序 + 增加日志）
    MQTTclient.on('message', (topic, message) => {
      const msgStr = message.toString();
      console.log(`【MQTT接收】主题: ${topic}，内容: ${msgStr}`);

      try {
        const msgData = JSON.parse(msgStr);

        // 第一步：先处理hostname/confirm（完善myHostname）
        if (topic === 'hostname/confirm') {
          const remoteHostname = msgData.myHostname;
          if (remoteHostname === null && myHostname) {
            const replyMsg = { myHostname: myHostname };
            MQTTclient.publish('hostname/confirm', JSON.stringify(replyMsg));
            console.log('收到注册请求，回复自己的名字：', myHostname);
          } else if (remoteHostname && typeof remoteHostname === 'string') {
            MQTTclientNameList.add(remoteHostname);
            console.log('收到客户端名字，更新列表：', Array.from(MQTTclientNameList));
          }
        }

        // 第二步：处理view_adjust（依赖myHostname，单独try-catch避免影响其他逻辑）
        try {
          if (!myHostname) return;
          if (topic === `${myHostname}/view_adjust`) {
            console.log(`【指令接收】${myHostname}收到视角调整指令:`, msgData.order);
            const order = msgData.order;
            switch (order) {
              case 'camera_lookDown': camera_lookDown(viewer); break;
              case 'camera_lookUp': camera_lookUp(viewer); break;
              case 'camera_lookLeft': camera_lookLeft(viewer); break;
              case 'camera_lookRight': camera_lookRight(viewer); break;
              case 'camera_moveDown': camera_moveDown(viewer); break;
              case 'camera_moveUp': camera_moveUp(viewer); break;
              case 'camera_moveLeft': camera_moveLeft(viewer); break;
              case 'camera_moveRight': camera_moveRight(viewer); break;
              case 'camera_moveForward': camera_moveForward(viewer); break;
              case 'camera_moveBackward': camera_moveBackward(viewer); break;
              case 'camera_reset': update_camera_info(viewer, myHostname); break;
              case 'camera_position': move_to_camera_position(viewer,myHostname); break;
              default: console.warn('未知指令:', order);
            }
            // 执行完指令后发送截图（避免重复调用）
            capture_send_image(viewer, MQTTclient);
          }
        } catch (e) {
          console.error(`处理${myHostname}/view_adjust失败:`, e);
        }

        // 第三步：处理truck_adjust
        try{
          if (!myHostname) return;
          if (topic === `${myHostname}/truck_adjust`) {
            console.log(`【指令接收】${myHostname}收到卡车调整指令:`, msgData.order);
            const order = msgData.order;
            const info = msgData.info;
            const vehicle_id = msgData.vehicle_id;

            switch (order) {
              case 'Update_Truck_fake_Coords':
                if (info && vehicle_id) {
                  const xRatio = Number(info[0]);
                  const yRatio = Number(info[1]);
                  // // camera1 的特殊限制
                  // if (myHostname === 'camera1' && yRatio >= 0.75) {
                  //   console.warn(`⚠️ [${myHostname}] yRatio=${yRatio.toFixed(4)} >= 0.7904，超出限制范围，拒绝发送`);
                  //   break; // 阻止发送
                  // }
                  const width = viewer.container.clientWidth;
                  const height = viewer.container.clientHeight;
                  const pos = new Cesium.Cartesian2(
                      width * xRatio,
                      height * yRatio
                  );
                  const pickRay = viewer.camera.getPickRay(pos);
                  const nextPosition = viewer.scene.globe.pick(pickRay, viewer.scene);
                  if (nextPosition) {
                    const message = {
                      'order': 'Update_Truck_real_Coords',
                      'info': nextPosition,  //0~1范围的位置数组
                      'vehicle_id': vehicle_id
                    }
                    MQTTclient.publish("camera0/truck_adjust", JSON.stringify(message));
                  }
                } else {
                  console.warn('Update_Truck_Coords指令缺少有效的info参数');
                }
                break;

              case 'Update_Truck_real_Coords':
                if (info && vehicle_id) {
                  create_use_TruckEntity(viewer, vehicle_id, info)
                } else {
                  console.warn('Update_Truck_Coords指令缺少有效的info参数');
                }
                break;
            }
          }
        }catch (e){
          console.error(`处理${myHostname}/truck_adjust失败:`, e);
        }

      } catch (e) {
        console.error('解析MQTT消息JSON失败:', e, '原始内容:', msgStr);
      }
    });

    // 补充重连逻辑：重连后重新订阅
    MQTTclient.on('reconnect', () => {
      console.log('MQTT 正在重连...');
      // 重新订阅hostname/confirm
      MQTTclient.subscribe('hostname/confirm', (err) => {
        if (err) console.error('重连后订阅hostname/confirm失败:', err);
      });
      // 重新订阅view_adjust
      subscribe_Adjust();
    });

    // 保留原有错误、关闭处理
    MQTTclient.on('error', (err) => console.error('MQTT 连接错误:', err));
    MQTTclient.on('close', () => console.log('MQTT 连接已关闭'));

  } catch (error) {
    console.error('MQTT 连接异常:', error);
  }

  // 创建卡车实体
  const truck = viewer.entities.add({
    name: 'truck_demo',
    position:Cesium.Cartesian3.fromDegrees(121.39115, 31.47405, 0),
    model: {
      uri: '/Model/truck_yes.glb',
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
      case 'z': // 显示中心点坐标5秒
        Show_CenterPoint_For5s(viewer,centerPointEntity);
        break;
      case 't': // 更改卡车模型位置 truck
        Update_Truck_Coords(viewer,truck);
        break;
      case 'w':
        capture_send_image(viewer)
        break;
      case 'd': // 开启/结束绘制模式（黄色线）
        toggleDrawingMode(viewer, Cesium.Color.YELLOW);
        break;
      case 'f': // 开启/结束绘制模式（红色线）
        toggleDrawingMode(viewer, Cesium.Color.RED);
        break;
      case 'c': // 清除所有绘制内容
        clearAllDrawings(viewer);
        break;
    }
  });

  //检测画面移动后发送图像
  document.addEventListener('mousemove', (e) => {
    const currentTime = Date.now();
    // 使用节流控制，避免发送过于频繁
    if (currentTime - lastCaptureTime >= 500) {
      lastCaptureTime = currentTime;
      capture_send_image(viewer, MQTTclient);
    }
  });

});


// 功能函数区域

function create_use_TruckEntity(viewer, truckName, nextPosition) {
  // 检查是否已存在同名卡车
  if (trucks[truckName]) {
    console.warn(`卡车 ${truckName} 已存在`);
    // 获取卡车当前位置
    const currentPosition = trucks[truckName].position.getValue();
    // 调用已有的 updateTruckOrientation 函数来同时更新方向
    updateTruckOrientation(trucks[truckName], currentPosition, nextPosition)
    smoothMoveToPosition(trucks[truckName], currentPosition, nextPosition)
    return 0;
  }
  // 创建卡车实体
  const truck = viewer.entities.add({
    name: truckName,
    position: nextPosition,
    model: {
      uri: '/Model/truck_yes.glb',
      minimumPixelSize: 0.5,
      silhouetteSize: 1,
      silhouetteColor: Cesium.Color.RED,
      distanceDisplayCondition: new Cesium.DistanceDisplayCondition(0, 4000),
    }
  });
  // 存储卡车实体
  trucks[truckName] = truck;
  console.log(`卡车 ${truckName} 已创建`);
  return 0;
}

// 保存所有相机参数
function update_camera_info(viewer, myHostname) {
  const width = viewer.container.clientWidth;
  const height = viewer.container.clientHeight;

  const cameraParams = {
    // 用于调整摄像头位置
    cameraPosition : viewer.camera.position.clone(),
    heading : viewer.camera.heading,
    pitch : viewer.camera.pitch,
    roll : viewer.camera.roll,
    fov : viewer.camera.frustum.fov,
    near : viewer.camera.frustum.near,
    far : viewer.camera.frustum.far,
    clientWidth : width,
    clientHeight : height,
    // 用于计算重叠区域
    topLeft : viewer.scene.globe.pick(viewer.camera.getPickRay(new Cesium.Cartesian2(0, 0)), viewer.scene),
    bottomLeft : viewer.scene.globe.pick(viewer.camera.getPickRay(new Cesium.Cartesian2(0, height)), viewer.scene),
    topRight : viewer.scene.globe.pick(viewer.camera.getPickRay(new Cesium.Cartesian2(width, 0)), viewer.scene),
    bottomRight : viewer.scene.globe.pick(viewer.camera.getPickRay(new Cesium.Cartesian2(width, height)), viewer.scene)
  };

  // 保存
  const dataToSave = { cameraParams };
  localStorage.setItem(myHostname, JSON.stringify(dataToSave));
  console.log(`相机 ${myHostname} 参数已保存`);
}

//定位摄像头
function move_to_camera_position(viewer, myHostname) {
  //使用保存的相机参数计算正确朝向
  const savedData = localStorage.getItem(myHostname);
  if (savedData) {
    const data = JSON.parse(savedData);
    const { cameraParams } = data;
    const cameraPosition = cameraParams.cameraPosition

    // 直接使用保存的朝向参数（避免用当前viewer的错误朝向）
    viewer.camera.setView({
      destination: cameraPosition,
      orientation: {
        heading: cameraParams.heading,
        pitch: cameraParams.pitch,
        roll: cameraParams.roll
      }
    });

    // // 将摄像头参数保存为TXT文件
    // saveCameraParamsToTxt(myHostname, cameraParams);
  }
  console.log(`已移动到 ${myHostname} 位置，使用保存的朝向参数`);
}

// 将摄像头参数保存为TXT文件
function saveCameraParamsToTxt(cameraName, cameraParams) {
  try {const content = `
${cameraParams.cameraPosition.x}
${cameraParams.cameraPosition.y}
${cameraParams.cameraPosition.z}
${cameraParams.heading}
${cameraParams.pitch}
${cameraParams.roll}
${cameraParams.clientWidth}
${cameraParams.clientHeight}
`;

    // 创建Blob对象
    const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });

    // 创建下载链接
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `${cameraName}.txt`;

    // 触发下载
    document.body.appendChild(link);
    link.click();

    // 清理
    document.body.removeChild(link);
    URL.revokeObjectURL(url);

    console.log(`摄像头参数已保存为: ${cameraName}.txt`);
  } catch (error) {
    console.error('保存摄像头参数到TXT文件时出错:', error);
  }
}

// 智能尺寸调整函数
function smartResizeFromStorage(myHostname) {
  const savedData = localStorage.getItem(myHostname);
  if (!savedData) {
    console.log('未找到存储的相机数据');
    return false;
  }

  try {
    const data = JSON.parse(savedData);
    const { clientWidth, clientHeight } = data.cameraParams;

    // 验证尺寸合理性
    if (clientWidth > 0 && clientHeight > 0) {
      // 限制最小尺寸
      const minWidth = 400;
      const minHeight = 300;
      const finalWidth = Math.max(clientWidth, minWidth);
      const finalHeight = Math.max(clientHeight, minHeight);

      // 应用尺寸调整
      applyDimensionChange(finalWidth, finalHeight);

      console.log(`成功应用${myHostname}的存储尺寸: ${finalWidth}×${finalHeight}`);
      return true;
    }
  } catch (error) {
    console.error('应用存储尺寸时出错:', error);
  }

  return false;
}

// 实际执行尺寸变更
function applyDimensionChange(width, height) {
  const container = document.getElementById('cesiumContainer');
  if (!container) return;

  // 动画过渡效果
  container.style.transition = 'width 0.3s ease, height 0.3s ease';
  container.style.width = width + 'px';
  container.style.height = height + 'px';

  // 更新相关变量
  if (window.viewer) {
    setTimeout(() => {
      window.viewer.resize();
      window.viewer.scene.render(); // 强制重新渲染
    }, 300);
  }

  // 移除过渡效果
  setTimeout(() => {
    container.style.transition = '';
  }, 300);
}


// 清除所有绘制的折线和本地存储
function clearAllDrawings(viewer) {
  // 清除所有已绘制的折线
  drawnPolylines.forEach(polyline => {
    try {
      viewer.entities.removeById(polyline.id);
    } catch (error) {
      console.warn('删除实体时出错:', error);
    }
  });

  // 清除所有临时折线（如果存在）
  if (activePolyline) {
    viewer.entities.remove(activePolyline);
    activePolyline = null;
  }

  // 清除所有绘制的点标记
  const entitiesToRemove = [];
  viewer.entities.values.forEach(entity => {
    if (entity.name &&
        (entity.name.startsWith('point_') ||
            entity.name.startsWith('polyline_') ||
            entity.name.startsWith('loaded_polyline_') ||
            entity.name === 'drawHint')) {
      entitiesToRemove.push(entity);
    }
  });

  entitiesToRemove.forEach(entity => {
    viewer.entities.remove(entity);
  });

  // 清空内存中的数据
  drawnPolylines = [];
  drawingPoints = [];

  // 清除本地存储
  localStorage.removeItem('cesium_polylines');

  console.log('所有绘制内容和本地存储已清除');
}


// 切换绘制模式 - 支持不同颜色
function toggleDrawingMode(viewer, color = Cesium.Color.YELLOW) {
  if (drawingMode) {
    // 结束绘制模式
    endDrawing(viewer);
  } else {
    // 开始绘制模式
    startDrawing(viewer, color);
  }
}

// 开始绘制
function startDrawing(viewer, color = Cesium.Color.YELLOW) {
  drawingMode = true;
  drawingPoints = [];
  currentDrawingColor = color;

  console.log(`进入绘制模式，点击地图添加折线节点，再次按D/F键结束绘制，当前颜色：${color === Cesium.Color.YELLOW ? '黄色' : '红色'}`);

  // 启用鼠标点击事件处理器
  enableMouseHandler(viewer);

  // 临时添加一个提示标签
  const hintEntity = viewer.entities.add({
    name: 'drawHint',
    position: Cesium.Cartesian3.fromDegrees(0, 0),
    label: {
      text: `绘制模式：点击地图添加节点，按D/F键结束 (${color === Cesium.Color.YELLOW ? '黄色' : '红色'})`,
      font: '16px sans-serif',
      fillColor: color,
      outlineColor: Cesium.Color.BLACK,
      outlineWidth: 2,
      style: Cesium.LabelStyle.FILL_AND_OUTLINE,
      verticalOrigin: Cesium.VerticalOrigin.BOTTOM,
      pixelOffset: new Cesium.Cartesian2(0, -25)
    }
  });

  // 设置一个全局变量供鼠标事件使用
  window.drawHintEntity = hintEntity;
}


// 结束绘制
function endDrawing(viewer) {
  drawingMode = false;

  // 移除提示标签
  if (window.drawHintEntity) {
    viewer.entities.remove(window.drawHintEntity);
    window.drawHintEntity = null;
  }

  // 如果当前有正在绘制的折线且点数大于1，则完成绘制
  if (activePolyline && drawingPoints.length > 1) {
    finishPolyline(viewer);
  }

  // 禁用鼠标事件处理器
  disableMouseHandler();

  console.log('退出绘制模式');
}

// 启用鼠标点击事件处理器
function enableMouseHandler(viewer) {
  if (mouseHandler) {
    mouseHandler.destroy();
  }

  mouseHandler = new Cesium.ScreenSpaceEventHandler(viewer.scene.canvas);

  mouseHandler.setInputAction((movement) => {
    if (!drawingMode) return;

    const pickedObject = viewer.scene.pick(movement.position);
    if (Cesium.defined(pickedObject) && Cesium.defined(pickedObject.id)) {
      // 如果点击的是已有实体，不处理
      return;
    }

    // 获取点击位置的笛卡尔坐标
    const cartesian = viewer.scene.globe.pick(
        viewer.camera.getPickRay(movement.position),
        viewer.scene
    );

    if (cartesian) {
      // 将笛卡尔坐标转换为经纬度
      const cartographic = Cesium.Cartographic.fromCartesian(cartesian);
      const longitude = Cesium.Math.toDegrees(cartographic.longitude);
      const latitude = Cesium.Math.toDegrees(cartographic.latitude);
      const height = cartographic.height;

      // 添加点到数组
      const point = {
        longitude: longitude,
        latitude: latitude,
        height: height
      };

      drawingPoints.push(point);

      // 添加点标记
      addPointMarker(viewer, cartesian, drawingPoints.length);

      // 创建或更新折线
      createOrUpdatePolyline(viewer);
    }
  }, Cesium.ScreenSpaceEventType.LEFT_CLICK);
}

// 禁用鼠标事件处理器
function disableMouseHandler() {
  if (mouseHandler) {
    mouseHandler.destroy();
    mouseHandler = null;
  }
}

// 添加点标记
function addPointMarker(viewer, position, index) {
  viewer.entities.add({
    name: `point_${index}`,
    position: position,
    point: {
      pixelSize: 8,
      color: Cesium.Color.BLUE,
      outlineColor: Cesium.Color.WHITE,
      outlineWidth: 2,
      heightReference: Cesium.HeightReference.CLAMP_TO_GROUND
    },
    label: {
      text: index.toString(),
      font: '12px sans-serif',
      fillColor: Cesium.Color.WHITE,
      outlineColor: Cesium.Color.BLACK,
      outlineWidth: 1,
      style: Cesium.LabelStyle.FILL_AND_OUTLINE,
      verticalOrigin: Cesium.VerticalOrigin.BOTTOM,
      pixelOffset: new Cesium.Cartesian2(0, -15),
      heightReference: Cesium.HeightReference.CLAMP_TO_GROUND
    }
  });
}

// 创建或更新折线
function createOrUpdatePolyline(viewer) {
  // 如果存在旧的折线，先移除
  if (activePolyline) {
    viewer.entities.remove(activePolyline);
  }

  if (drawingPoints.length < 2) return;

  // 将点转换为笛卡尔坐标数组
  const positions = drawingPoints.map(point =>
      Cesium.Cartesian3.fromDegrees(
          point.longitude,
          point.latitude,
          point.height
      )
  );

  // 创建新的折线
  activePolyline = viewer.entities.add({
    name: 'temp_polyline',
    polyline: {
      positions: positions,
      width: 3,
      material: currentDrawingColor, // 使用当前绘制颜色
      clampToGround: true
    }
  });
}


// 完成折线绘制
function finishPolyline(viewer) {
  if (drawingPoints.length < 2) {
    console.log('至少需要两个点才能形成折线');
    return;
  }

  // 创建永久折线
  const positions = drawingPoints.map(point =>
      Cesium.Cartesian3.fromDegrees(
          point.longitude,
          point.latitude,
          point.height
      )
  );

  const polylineEntity = viewer.entities.add({
    name: `polyline_${Date.now()}`,
    polyline: {
      positions: positions,
      width: 3,
      material: currentDrawingColor, // 使用当前绘制颜色
      clampToGround: true
    }
  });

  // 保存到已绘制折线数组
  drawnPolylines.push({
    id: polylineEntity.id,
    points: [...drawingPoints],
    color: currentDrawingColor // 保存颜色信息
  });

  // 保存到本地存储
  savePolylinesToStorage();

  // 清空临时数据
  drawingPoints = [];
  activePolyline = null;

  console.log(`折线绘制完成，共${positions.length}个点，颜色：${currentDrawingColor === Cesium.Color.RED ? '红色' : '黄色'}`);
}



// 保存折线到本地存储

function savePolylinesToStorage() {
  const polylinesData = drawnPolylines.map(polyline => ({
    id: polyline.id,
    points: polyline.points,
    color: {
      red: polyline.color.red,
      green: polyline.color.green,
      blue: polyline.color.blue,
      alpha: polyline.color.alpha
    },
    // 添加颜色名称标识，方便调试和恢复
    colorName: isRedColor(polyline.color) ? 'RED' : 'YELLOW'
  }));

  localStorage.setItem('cesium_polylines', JSON.stringify(polylinesData));
  console.log('折线数据已保存到本地存储');
}

// 辅助函数：判断是否为红色
function isRedColor(color) {
  // 红色的典型RGB值：red=1, green=0, blue=0
  return color.red === 1.0 && color.green === 0.0 && color.blue === 0.0;
}

// 辅助函数：判断是否为黄色
function isYellowColor(color) {
  // 黄色的典型RGB值：red=1, green=1, blue=0
  return color.red === 1.0 && color.green === 1.0 && color.blue === 0.0;
}


// 从本地存储加载折线
function loadPolylinesFromStorage(viewer) {
  try {
    const storedData = localStorage.getItem('cesium_polylines');
    if (storedData) {
      const polylinesData = JSON.parse(storedData);

      polylinesData.forEach(polylineData => {
        const positions = polylineData.points.map(point =>
            Cesium.Cartesian3.fromDegrees(
                point.longitude,
                point.latitude,
                point.height
            )
        );

        // 重建颜色对象 - 优先使用颜色名称，然后使用RGBA值
        let materialColor;

        // 如果有颜色名称标识，优先使用
        if (polylineData.colorName === 'RED') {
          materialColor = Cesium.Color.RED;
        } else if (polylineData.colorName === 'YELLOW') {
          materialColor = Cesium.Color.YELLOW;
        } else {
          // 否则使用RGBA值重建颜色
          if (polylineData.color) {
            materialColor = new Cesium.Color(
                polylineData.color.red,
                polylineData.color.green,
                polylineData.color.blue,
                polylineData.color.alpha
            );

            // 验证重建的颜色是否正确
            if (isRedColor(materialColor)) {
              console.log('检测到红色线条');
            } else if (isYellowColor(materialColor)) {
              console.log('检测到黄色线条');
            } else {
              console.log('检测到其他颜色线条', materialColor);
            }
          } else {
            // 默认颜色
            materialColor = Cesium.Color.YELLOW;
          }
        }

        const polylineEntity = viewer.entities.add({
          name: `loaded_polyline_${Date.now()}_${Math.random()}`,
          polyline: {
            positions: positions,
            width: 3,
            material: materialColor,
            clampToGround: true
          }
        });

        // 添加到已绘制折线数组
        drawnPolylines.push({
          id: polylineEntity.id,
          points: polylineData.points,
          color: materialColor
        });

        // console.log(`加载线条，颜色：${materialColor === Cesium.Color.RED ? '红色' : '黄色'}`);
      });

      console.log(`从本地存储加载了${polylinesData.length}条折线`);
    } else {
      console.log('没有找到已保存的折线数据');
    }
  } catch (error) {
    console.error('加载折线数据失败:', error);
  }
}



// 调整车辆方向
function updateTruckOrientation(truck, currentPosition, nextPosition) {
  if (!currentPosition || !nextPosition) return;

  // 将笛卡尔坐标转换为经纬度坐标
  const currentCartographic = Cesium.Cartographic.fromCartesian(currentPosition);
  const nextCartographic = Cesium.Cartographic.fromCartesian(nextPosition);

  // 计算经度差和纬度差
  const dLon = nextCartographic.longitude - currentCartographic.longitude;
  const dLat = nextCartographic.latitude - currentCartographic.latitude;

  // 修正：使用正确的航向角计算公式
  // Cesium中的航向角是相对于正北方向，顺时针为正
  // 使用atan2计算角度，但需要调整参数顺序和符号
  let heading = Math.atan2(dLon, dLat);

  // 修正：调整90度偏差
  // 由于Cesium的坐标系和常规数学坐标系有90度差异，需要调整
  heading = heading - Math.PI / 2; // 减去90度修正偏差

  // 确保角度在0到2π之间
  if (heading < 0) {
    heading += 2 * Math.PI;
  }

  // 创建航向角、俯仰角、横滚角对象
  const pitch = 0;
  const roll = 0;
  const hpr = new Cesium.HeadingPitchRoll(heading, pitch, roll);

  // 使用您提供的方法创建方向四元数
  // 更新车辆方向
  truck.orientation = Cesium.Transforms.headingPitchRollQuaternion(currentPosition, hpr);
}

// 两秒内平滑移动函数
function smoothMoveToPosition(truck, currentPosition, nextPosition) {
  // 记录开始时间
  const startTime = Date.now();
  const duration = 2000; // 2秒

  // 获取起始和结束位置的经纬度信息
  const startCartographic = Cesium.Cartographic.fromCartesian(currentPosition);
  const endCartographic = Cesium.Cartographic.fromCartesian(nextPosition);

  // 动画函数
  function animate() {
    const elapsed = Date.now() - startTime;
    const progress = Math.min(elapsed / duration, 1.0);

    if (progress < 1.0) {
      // 线性插值计算当前位置
      const currentLongitude = Cesium.Math.lerp(
          startCartographic.longitude,
          endCartographic.longitude,
          progress
      );
      const currentLatitude = Cesium.Math.lerp(
          startCartographic.latitude,
          endCartographic.latitude,
          progress
      );
      const currentHeight = Cesium.Math.lerp(
          startCartographic.height,
          endCartographic.height,
          progress
      );

      // 设置当前位置
      const currentPosition = Cesium.Cartesian3.fromRadians(
          currentLongitude,
          currentLatitude,
          currentHeight
      );
      truck.position = currentPosition;

      // 继续动画
      requestAnimationFrame(animate);
    } else {
      // 动画完成，确保最终位置准确
      truck.position = nextPosition;
    }
  }

  // 开始动画
  requestAnimationFrame(animate);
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
        // console.log(message);
        MQTTclient.publish('Adjust/view_send', JSON.stringify(message), (err) => {
          if (err) {
            console.error('图像发送失败:', err);
          } else {
            // console.log('图像发送成功');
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


// 更换卡车位置
function Update_Truck_Coords(viewer,truck){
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
    truck.position = cartesian;
  } else {
    console.log('无法确定点击位置');
  }
}

// 从本地存储加载摄像头位置信息
// 修复后的加载函数（兼容新旧数据结构）
function Load_Camera_Info(camera, name) {
  const savedData = localStorage.getItem(name);
  if (savedData) {
    try {
      const parsedData = JSON.parse(savedData);

      // 兼容旧数据结构
      if (parsedData.cameraPosition) {
        // 旧格式：{position: ..., cameraPosition: ...}
        camera.position.setValue(parsedData.cameraPosition);
        console.log(`已加载${name}旧格式数据`);
      } else if (parsedData.cameraParams) {
        // 新格式：{position: ..., cameraParams: ...}
        camera.position.setValue(parsedData.cameraParams.cameraPosition);
        console.log(`已加载${name}新格式数据`);
      } else {
        console.warn(`未知的数据格式:`, parsedData);
        return;
      }

    } catch (error) {
      console.error('加载摄像头信息失败:', error);
      alert('加载摄像头信息失败！');
    }
  } else {
    alert('未找到保存的摄像头信息！');
  }
}


// 更新中心点坐标
function Update_CenterPoint_Coords(viewer,PointEntity){
  // 获取屏幕中心位置
  // 只需要找到容器的长宽即可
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
    PointEntity.position = cartesian;
    // 更新标签文本
    PointEntity.label.text = `${PointEntity.name}\n${cartesian.toString()}`;
  }
}


// 显示测试点坐标5s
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
