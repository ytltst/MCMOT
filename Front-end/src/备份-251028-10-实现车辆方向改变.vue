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
let hideTimer = null;
let MQTTclient = null;
let cartesian_list = {};
let viewer = null; // 将viewer提升到全局

// 新增：车辆管理相关变量
let trucks = []; // 存储所有卡车实体
let currentTruckIndex = 0; // 当前正在编辑的车辆索引
let currentPointIndex = 0; // 当前正在编辑的点索引
let truckTrajectories = []; // 存储所有车辆的轨迹数据
let isRecordingMode = false; // 是否处于记录模式
let isPlaying = false; // 播放状态
let playbackStartTimes = []; // 每辆车的播放开始时间
let currentPlaybackPositions = []; // 每辆车的当前播放位置

// 新增：时间控制相关变量
let trajectoryStartTime = null; // 轨迹开始时间（UTC）
let trajectoryEndTime = null; // 轨迹结束时间（UTC）
let isTimeControlEnabled = false; // 是否启用时间控制

onMounted(async () => {
  viewer = new Cesium.Viewer('cesiumContainer', {
    infoBox: true,
    geocoder: false,
    homeButton: true,
    sceneModePicker: true,
    baseLayerPicker: true,
    navigationHelpButton: false,
    animation: true,
    timeline: true,
    fullscreenButton: false,
  });

  // 版权信息和数据归属隐藏
  viewer.cesiumWidget.creditContainer.style.display = 'none';

  // 设置时间轴和动画控件
  setupTimelineControls(viewer);

  // 添加高德影像图
  const atLayer = new Cesium.UrlTemplateImageryProvider({
    url: "https://webst02.is.autonavi.com/appmaptile?style=6&x={x}&y={y}&z={z}",
    minimumLevel: 3,
    maximumLevel: 18
  })
  viewer.imageryLayers.addImageryProvider(atLayer);

  // 初始化车辆轨迹数据
  initializeTruckData();

  // 创建30辆卡车
  for (let i = 0; i < 30; i++) {
    // 初始位置和方向
    const initialPosition = Cesium.Cartesian3.fromDegrees(121.3884, 31.4787, 0);
    const initialHeading = Cesium.Math.toRadians(0); // 初始朝向正北
    const initialHpr = new Cesium.HeadingPitchRoll(initialHeading, 0, 0);
    const initialOrientation = Cesium.Transforms.headingPitchRollQuaternion(initialPosition, initialHpr);

    const truck = viewer.entities.add({
      name: `truck${i}`,
      position: initialPosition,
      orientation: initialOrientation,
      model: {
        uri: '/Model/truck_yes.glb',
        minimumPixelSize: 0.5,
        silhouetteSize: 1,
        silhouetteColor: Cesium.Color.RED,
        distanceDisplayCondition: new Cesium.DistanceDisplayCondition(0, 4000),
      },
      label: {
        text: `卡车${i + 1}`,
        font: '14px Microsoft YaHei',
        fillColor: Cesium.Color.WHITE,
        outlineColor: Cesium.Color.BLACK,
        outlineWidth: 2,
        pixelOffset: new Cesium.Cartesian2(0, -40),
        show: false
      },
      path: {
        leadTime: 0,
        trailTime: 60, // 显示60秒的轨迹
        width: 3,
        material: new Cesium.PolylineGlowMaterialProperty({
          glowPower: 0.2,
          color: Cesium.Color.fromCssColorString(getTruckColor(i))
        }),
        resolution: 1
      }
    });
    trucks.push(truck);
    playbackStartTimes[i] = 0;
    currentPlaybackPositions[i] = 0;
  }

  // 连接EMQX（保持不变）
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
    })

    MQTTclient.on('connect', () => {
      console.log('已成功连接到 EMQX')
      MQTTclient.subscribe('Adjust/view_adjust', (err) => {
        if (err) {
          console.error('订阅主题失败:', err)
        } else {
          console.log('成功订阅主题: Adjust/view_adjust')
        }
      })
    })

    MQTTclient.on('message', (topic, message) => {
      console.log(`收到消息 - 主题: ${topic}, 内容: ${message.toString()}`)
      try {
        const msgData = JSON.parse(message.toString());
        const order = msgData.order;
        const info = msgData.info;

        switch(order) {
          case 'Update_Truck_Coords':
            if (info) {
              const xRatio = Number(info[0]);
              const yRatio = Number(info[1]);
              trucks[currentTruckIndex].position = new Cesium.ConstantPositionProperty(Cartesian_From_Ratio(xRatio, yRatio, cartesian_list));
            }
            break;
          default:
            console.log(`未知指令: ${order}`);
        }
      } catch (error) {
        console.error('消息解析错误:', error);
      }
    });

    MQTTclient.on('error', (err) => {
      console.error('MQTT 连接错误:', err)
    })

    MQTTclient.on('close', () => {
      console.log('MQTT 连接已关闭')
    })

    MQTTclient.on('reconnect', () => {
      console.log('MQTT 正在重连...')
    })
  } catch (error) {
    console.error('MQTT 连接异常:', error)
  }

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

  // 创建状态显示实体
  const statusEntity = viewer.entities.add({
    position: Cesium.Cartesian3.fromDegrees(121.38, 31.48, 0),
    label: {
      text: getStatusText(),
      font: '16px Microsoft YaHei',
      fillColor: Cesium.Color.YELLOW,
      outlineColor: Cesium.Color.BLACK,
      outlineWidth: 3,
      pixelOffset: new Cesium.Cartesian2(0, 0),
      show: true
    }
  });

  // 在中心点显示过程中 监听视角变动 更新中心点坐标
  viewer.camera.moveEnd.addEventListener(()=>{
    if(hideTimer){
      Update_CenterPoint_Coords(viewer,centerPointEntity)
    }
  });

  // 整体监听区域 - 增加新的按键功能
  document.addEventListener('keydown', (e)=>{
    switch(e.key.toLowerCase()) {
      case 'm': // 回到主视角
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
      case 'q': // 确认记录当前中心点位置
        if (centerPointEntity.position) {
          recordTrajectoryPoint(viewer, centerPointEntity);
          statusEntity.label.text = getStatusText();
        }
        break;
      case 'e': // 切换记录模式/播放模式
        toggleRecordingMode();
        statusEntity.label.text = getStatusText();
        break;
      case 'n': // 下一辆车
        if (currentTruckIndex < 29) {
          currentTruckIndex++;
          currentPointIndex = 0;
          statusEntity.label.text = getStatusText();
        }
        break;
      case 'p': // 上一辆车
        if (currentTruckIndex > 0) {
          currentTruckIndex--;
          currentPointIndex = 0;
          statusEntity.label.text = getStatusText();
        }
        break;
      case 'r': // 重置当前车辆的轨迹
        resetCurrentTruckTrajectory();
        statusEntity.label.text = getStatusText();
        break;
      case 's': // 保存所有轨迹数据
        saveTrajectoriesToLocalStorage();
        break;
      case 'l': // 加载轨迹数据
        loadTrajectoriesFromLocalStorage();
        statusEntity.label.text = getStatusText();
        break;
      case ' ': // 空格键开始/停止播放
        togglePlayback(viewer);
        statusEntity.label.text = getStatusText();
        break;
      case 'c': // 更改摄像头模型位置
        Update_Camera_Coords(viewer,camera);
        break;
      case 't': // 切换时间控制模式
        toggleTimeControlMode();
        statusEntity.label.text = getStatusText();
        break;
    }
  });

});

// 新增：设置时间轴控件
function setupTimelineControls(viewer) {
  // 设置时钟范围为未来24小时
  const startTime = Cesium.JulianDate.now();
  const stopTime = Cesium.JulianDate.addHours(startTime, 24, new Cesium.JulianDate());

  viewer.clock.startTime = startTime.clone();
  viewer.clock.stopTime = stopTime.clone();
  viewer.clock.currentTime = startTime.clone();
  viewer.clock.clockRange = Cesium.ClockRange.LOOP_STOP;
  viewer.clock.multiplier = 1;

  // 设置时间轴范围
  viewer.timeline.zoomTo(startTime, stopTime);
}

// 新增：切换时间控制模式
function toggleTimeControlMode() {
  isTimeControlEnabled = !isTimeControlEnabled;

  if (isTimeControlEnabled) {
    // 启用时间控制
    enableTimeControl();
  } else {
    // 禁用时间控制
    disableTimeControl();
  }
}

// 新增：启用时间控制
function enableTimeControl() {
  if (!viewer) return;

  // 计算轨迹时间范围
  calculateTrajectoryTimeRange();

  // 设置时钟范围为轨迹时间范围
  if (trajectoryStartTime && trajectoryEndTime) {
    viewer.clock.startTime = trajectoryStartTime.clone();
    viewer.clock.stopTime = trajectoryEndTime.clone();
    viewer.clock.currentTime = trajectoryStartTime.clone();
    viewer.timeline.zoomTo(trajectoryStartTime, trajectoryEndTime);
  }

  // 为每辆车创建基于时间的路径
  setupTimeBasedTruckPaths();

  // 开始动画
  viewer.clock.shouldAnimate = true;
}

// 新增：禁用时间控制
function disableTimeControl() {
  if (!viewer) return;

  // 停止动画
  viewer.clock.shouldAnimate = false;

  // 重置车辆位置到初始位置
  resetTrucksToInitialPositions();
}

// 新增：计算轨迹时间范围
function calculateTrajectoryTimeRange() {
  const now = Cesium.JulianDate.now();

  // 轨迹开始时间为当前时间
  trajectoryStartTime = now.clone();

  // 计算最长的轨迹时间（假设每段10秒）
  let maxPoints = 0;
  for (let i = 0; i < 30; i++) {
    if (truckTrajectories[i] && truckTrajectories[i].length > maxPoints) {
      maxPoints = truckTrajectories[i].length;
    }
  }

  // 轨迹结束时间 = 开始时间 + (最大点数-1) * 10秒
  const trajectoryDuration = (maxPoints - 1) * 10;
  trajectoryEndTime = Cesium.JulianDate.addSeconds(now, trajectoryDuration, new Cesium.JulianDate());
}

// 新增：设置基于时间的车辆路径
function setupTimeBasedTruckPaths() {
  if (!viewer) return;

  const startTime = viewer.clock.startTime;

  for (let i = 0; i < 30; i++) {
    if (truckTrajectories[i] && truckTrajectories[i].length > 1) {
      // 创建基于时间的位置属性
      const positionProperty = new Cesium.SampledPositionProperty();

      // 为每个轨迹点添加时间戳
      truckTrajectories[i].forEach((point, index) => {
        const pointTime = Cesium.JulianDate.addSeconds(startTime, index * 10, new Cesium.JulianDate());
        const position = Cesium.Cartesian3.fromDegrees(point.longitude, point.latitude, point.height);
        positionProperty.addSample(pointTime, position);
      });

      // 设置车辆位置属性
      trucks[i].position = positionProperty;

      // 使用速度方向属性自动计算车辆方向
      trucks[i].orientation = new Cesium.VelocityOrientationProperty(positionProperty);
    }
  }
}

// 新增：重置车辆到初始位置
function resetTrucksToInitialPositions() {
  for (let i = 0; i < 30; i++) {
    const initialPosition = Cesium.Cartesian3.fromDegrees(121.3884, 31.4787, 0);
    const initialHeading = Cesium.Math.toRadians(0);
    const initialHpr = new Cesium.HeadingPitchRoll(initialHeading, 0, 0);
    const initialOrientation = Cesium.Transforms.headingPitchRollQuaternion(initialPosition, initialHpr);

    trucks[i].position = initialPosition;
    trucks[i].orientation = initialOrientation;
  }
}

// 新增：初始化车辆数据
function initializeTruckData() {
  for (let i = 0; i < 30; i++) {
    truckTrajectories[i] = [];
    playbackStartTimes[i] = 0;
    currentPlaybackPositions[i] = 0;
  }
  // 尝试从本地存储加载数据
  loadTrajectoriesFromLocalStorage();
}

// 新增：获取状态文本
function getStatusText() {
  const mode = isRecordingMode ? '记录模式' : '播放模式';
  const truckInfo = `车辆: ${currentTruckIndex + 1}/30`;
  const pointInfo = `点位: ${currentPointIndex}/30`;
  const trajectoryInfo = `轨迹点数: ${truckTrajectories[currentTruckIndex].length}`;
  const playbackInfo = isPlaying ? '播放中...' : '已停止';
  const timeControlInfo = isTimeControlEnabled ? '时间控制: 开启' : '时间控制: 关闭';
  return `${mode} | ${truckInfo} | ${pointInfo} | ${trajectoryInfo} | ${playbackInfo} | ${timeControlInfo}`;
}

// 新增：记录轨迹点
function recordTrajectoryPoint(viewer, centerPointEntity) {
  if (!isRecordingMode) return;

  if (currentPointIndex < 30) {
    const position = centerPointEntity.position.getValue(viewer.clock.currentTime);
    if (position) {
      // 转换为可序列化的格式
      const cartographic = Cesium.Cartographic.fromCartesian(position);
      const pointData = {
        longitude: Cesium.Math.toDegrees(cartographic.longitude),
        latitude: Cesium.Math.toDegrees(cartographic.latitude),
        height: cartographic.height
      };

      truckTrajectories[currentTruckIndex][currentPointIndex] = pointData;
      currentPointIndex++;

      // 可视化显示已记录的点
      showRecordedPoint(viewer, pointData, currentTruckIndex, currentPointIndex - 1);
    }
  }
}

// 新增：显示已记录的点
function showRecordedPoint(viewer, pointData, truckIndex, pointIndex) {
  const position = Cesium.Cartesian3.fromDegrees(
      pointData.longitude,
      pointData.latitude,
      pointData.height
  );

  viewer.entities.add({
    position: position,
    point: {
      pixelSize: 8,
      color: Cesium.Color.fromCssColorString(getTruckColor(truckIndex)),
      outlineColor: Cesium.Color.WHITE,
      outlineWidth: 2
    },
    label: {
      text: `${truckIndex + 1}-${pointIndex + 1}`,
      font: '12px Microsoft YaHei',
      fillColor: Cesium.Color.WHITE,
      outlineColor: Cesium.Color.BLACK,
      outlineWidth: 1,
      pixelOffset: new Cesium.Cartesian2(0, -15)
    }
  });
}

// 新增：获取车辆颜色
function getTruckColor(index) {
  const colors = [
    '#FF0000', '#00FF00', '#0000FF', '#FFFF00', '#FF00FF',
    '#00FFFF', '#FFA500', '#800080', '#008000', '#000080',
    '#800000', '#808000', '#008080', '#808080', '#A52A2A',
    '#FFC0CB', '#FFD700', '#ADFF2F', '#DA70D6', '#20B2AA',
    '#F0E68C', '#D2B48C', '#8A2BE2', '#A0522D', '#DC143C',
    '#00CED1', '#00008B', '#B8860B', '#006400', '#8B008B'
  ];
  return colors[index % colors.length];
}

// 新增：切换记录模式
function toggleRecordingMode() {
  isRecordingMode = !isRecordingMode;
  currentPointIndex = 0;
}

// 新增：重置当前车辆轨迹
function resetCurrentTruckTrajectory() {
  truckTrajectories[currentTruckIndex] = [];
  currentPointIndex = 0;
}

// 新增：保存轨迹数据到本地存储
function saveTrajectoriesToLocalStorage() {
  const dataToSave = {
    trajectories: truckTrajectories,
    saveTime: new Date().toISOString()
  };
  localStorage.setItem('truckTrajectories', JSON.stringify(dataToSave));
  alert('轨迹数据已保存到本地存储！');
}

// 新增：从本地存储加载轨迹数据
function loadTrajectoriesFromLocalStorage() {
  const savedData = localStorage.getItem('truckTrajectories');
  if (savedData) {
    try {
      const parsedData = JSON.parse(savedData);
      truckTrajectories = parsedData.trajectories || [];
      alert('轨迹数据加载成功！');
    } catch (error) {
      console.error('加载轨迹数据失败:', error);
      alert('加载轨迹数据失败！');
    }
  } else {
    alert('未找到保存的轨迹数据！');
  }
}

// 修正：计算车辆方向（解决90度偏差问题）
function updateTruckOrientation(truckIndex, currentPosition, nextPosition) {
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
  const orientation = Cesium.Transforms.headingPitchRollQuaternion(currentPosition, hpr);

  // 更新车辆方向
  trucks[truckIndex].orientation = orientation;
}

// 新增：切换播放状态
function togglePlayback(viewer) {
  if (isTimeControlEnabled) {
    // 时间控制模式下，使用Cesium内置的动画控制
    viewer.clock.shouldAnimate = !viewer.clock.shouldAnimate;
    isPlaying = viewer.clock.shouldAnimate;
  } else {
    // 原有播放逻辑
    if (isPlaying) {
      stopPlayback();
    } else {
      startPlayback(viewer);
    }
  }
}

// 新增：开始播放轨迹
function startPlayback(viewer) {
  if (isPlaying) return;

  isPlaying = true;

  // 重置所有车辆的播放状态
  for (let i = 0; i < 30; i++) {
    playbackStartTimes[i] = Date.now();
    currentPlaybackPositions[i] = 0;
  }

  // 显示所有车辆标签
  trucks.forEach(truck => {
    truck.label.show = true;
  });

  // 创建动画循环
  const startTime = Date.now();

  function animate() {
    if (!isPlaying) return;

    const currentTime = Date.now();
    const elapsedTime = (currentTime - startTime) / 1000; // 转换为秒

    // 更新所有车辆位置
    let allFinished = true;

    for (let i = 0; i < 30; i++) {
      if (truckTrajectories[i] && truckTrajectories[i].length > 1) {
        // 计算当前车辆应该到达的位置
        const totalPoints = truckTrajectories[i].length;
        const totalTime = (totalPoints - 1) * 10; // 每段10秒
        const currentPos = Math.min(elapsedTime / 10, totalPoints - 1);

        currentPlaybackPositions[i] = currentPos;

        if (currentPos < totalPoints - 1) {
          allFinished = false;
        }

        // 线性插值计算当前位置
        const pointIndex = Math.floor(currentPos);
        const progress = currentPos - pointIndex;

        const currentPoint = truckTrajectories[i][pointIndex];
        const nextPoint = truckTrajectories[i][pointIndex + 1];

        // 计算插值位置
        const longitude = currentPoint.longitude + (nextPoint.longitude - currentPoint.longitude) * progress;
        const latitude = currentPoint.latitude + (nextPoint.latitude - currentPoint.latitude) * progress;
        const height = currentPoint.height + (nextPoint.height - currentPoint.height) * progress;

        const position = Cesium.Cartesian3.fromDegrees(longitude, latitude, height);
        trucks[i].position = position;

        // 更新车辆方向（只有在有下一个点时才更新）
        if (pointIndex < totalPoints - 1) {
          const currentPosition = Cesium.Cartesian3.fromDegrees(
              currentPoint.longitude, currentPoint.latitude, currentPoint.height);
          const nextPosition = Cesium.Cartesian3.fromDegrees(
              nextPoint.longitude, nextPoint.latitude, nextPoint.height);

          updateTruckOrientation(i, position, nextPosition);
        }
      }
    }

    // 如果所有车辆都完成轨迹，停止播放
    if (allFinished) {
      stopPlayback();
    } else {
      // 继续动画
      requestAnimationFrame(animate);
    }
  }

  // 开始动画
  animate();
}

// 新增：停止播放
function stopPlayback() {
  isPlaying = false;

  // 隐藏所有车辆标签
  trucks.forEach(truck => {
    truck.label.show = false;
  });
}

function capture_send_image(viewer, MQTTclient) {
  try {
    viewer.scene.render();
    requestAnimationFrame(() => {
      const canvas = viewer.scene.canvas;
      const dataUrl = canvas.toDataURL('image/jpeg', 0.5);

      if (MQTTclient && MQTTclient.connected) {
        const imageData = dataUrl.split(',')[1];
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
      }
    });
  } catch (error) {
    console.error('图像捕获或发送失败:', error);
  }
}

// 原有的坐标更新函数（保持不变）
function Update_Camera_Coords(viewer,camera){
  const center = new Cesium.Cartesian2(
      viewer.container.clientWidth/2,
      viewer.container.clientHeight/2
  );

  const pickRay = viewer.camera.getPickRay(center);
  const cartesian = viewer.scene.globe.pick(pickRay, viewer.scene);
  if (cartesian) {
    const cameraCurrentPosition = camera.position.getValue();
    const cameraCartographic = Cesium.Cartographic.fromCartesian(cameraCurrentPosition);
    const originalHeight = cameraCartographic.height;
    const clickCartographic = Cesium.Cartographic.fromCartesian(cartesian);
    clickCartographic.height = originalHeight;
    const newcameraPosition = Cesium.Cartesian3.fromRadians(
        clickCartographic.longitude,
        clickCartographic.latitude,
        clickCartographic.height
    );
    camera.position.setValue(newcameraPosition);
  }
}

function Update_CenterPoint_Coords(viewer,centerPointEntity){
  const center = new Cesium.Cartesian2(
      viewer.container.clientWidth/2,
      viewer.container.clientHeight/2
  );

  const pickRay = viewer.camera.getPickRay(center);
  const cartesian = viewer.scene.globe.pick(pickRay, viewer.scene);
  if (cartesian) {
    centerPointEntity.position = cartesian;
    centerPointEntity.label.text = `中心点\n${cartesian.toString()}`;
  }
}

function Show_CenterPoint_For5s(viewer,centerPointEntity){
  if (hideTimer) {
    clearTimeout(hideTimer);
    hideTimer = null;
  }
  Update_CenterPoint_Coords(viewer,centerPointEntity);
  hideTimer = setTimeout(() => {
    centerPointEntity.position=null;
    hideTimer = null;
  }, 5000);
}

function Cartesian_From_Ratio(xRatio, yRatio, cartesian_list) {
  if (!cartesian_list.topLeft || !cartesian_list.topRight ||
      !cartesian_list.bottomLeft || !cartesian_list.bottomRight) {
    console.warn('缺少必要的关键点坐标');
    return undefined;
  }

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

  const result = Cesium.Cartesian3.lerp(
      topInterpolated,
      bottomInterpolated,
      yRatio,
      new Cesium.Cartesian3()
  );
  return result;
}
</script>

<template>
  <div id="cesiumContainer" ref="cesiumContainer">
    <div style="position: absolute; top: 10px; left: 10px; background: rgba(0,0,0,0.7); color: white; padding: 10px; border-radius: 5px;">
      <div>操作说明：</div>
      <div>Z - 显示中心点 | Q - 记录点位 | E - 切换模式</div>
      <div>N - 下一辆车 | P - 上一辆车 | R - 重置轨迹</div>
      <div>S - 保存数据 | L - 加载数据 | 空格 - 播放/停止</div>
      <div>T - 切换时间控制 | 车头自动朝向行进方向</div>
      <div>时间控制模式：使用Cesium时间轴控制车辆移动</div>
    </div>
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