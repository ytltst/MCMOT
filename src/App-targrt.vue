<script setup>
import * as Cesium from 'cesium';
import "./Widgets/widgets.css";
import {computed, onMounted, onUnmounted, ref, watch} from "vue";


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
let drawingMode = false; // 绘制模式状态
let drawingPoints = []; // 存储绘制点的数组
let activePolyline = null; // 当前正在绘制的折线
let drawnPolylines = []; // 存储已完成的折线
let mouseHandler = null;// 添加绘制事件处理器
let currentDrawingColor = Cesium.Color.YELLOW; // 当前绘制颜色
let lastCaptureTime = 0;// 节流控制变量
let eventSocket = null;
let cesiumViewer = null;
let cameraProjectionViewers = {};
let databaseRefreshTimer = null;
let mapRenderCleanupTimer = null;
let truckAnimations = {}; // 存储每辆车当前的移动动画，避免多个动画叠加
let truckLastSeenAt = {}; // 记录每辆车最后一次收到有效位置的时间
let trackEntityKeyMap = {}; // camera_id:track_id -> 稳定实体ID，避免ReID换全局ID时实体闪烁
let websocketClientNameList = new Set(); // 存储已存在的客户端名
let myHostname = 'camera0'; // 当前客户端的名字
let trucks = {}; // 存储所有卡车实体，以名字为键

const CAMERA_VIEW_PARAMS = {
  1: {
    position: new Cesium.Cartesian3(-2836307.3575420454, 4647686.781971996, 3310798.4721971285),
    heading: 5.533646690764719,
    pitch: -0.23347198167983563,
    roll: 0.000001574994333175539,
    clientWidth: 1320,
    clientHeight: 750,
  },
  2: {
    position: new Cesium.Cartesian3(-2836051.2986172317,4647760.709208144,3310910.653792414),
    heading: 0.8989165495340092,
    pitch: -0.10512529833548778,
    roll: 6.283183654620013,
    clientWidth: 1320,
    clientHeight: 750,
  },
  3: {
    position: new Cesium.Cartesian3(-2835992.5357534657, 4647807.543446494, 3310921.8896598183),
    heading: 5.240828462688298,
    pitch: -0.23167240447005377,
    roll: 6.283182759147255,
    clientWidth: 1320,
    clientHeight: 750,
  },
};
const ACTIVE_POSITION_MAX_AGE_SECONDS = 10; // 后端/ReID偶发延迟时不立即丢弃车辆
const TRUCK_ENTITY_STALE_SECONDS = 15; // 超过该时间仍无任何位置更新才删除模型
const MOVE_ANIMATION_DURATION_MS = 800;
const MIN_MOVE_DISTANCE_METERS = 0.3;
const TRUCK_MODEL_SCALE = 0.18;
const TRUCK_ENTITY_PREFIX = 'tracked_vehicle:';

const currentPanel = ref('map');
const isControlsMinimized = ref(false);
const showMapHint = ref(true);
const positionsPayload = ref(null);
const videoPayload = ref(null);
const databasePayload = ref(null);
const positionsConnected = ref(false);
const videoConnected = ref(false);
const databaseConnected = ref(false);
const realtimeSockets = [];

const positions = computed(() => positionsPayload.value?.data ?? []);
const videoFrames = computed(() => videoPayload.value?.data ?? []);
const databaseRecords = computed(() => databasePayload.value?.data ?? []);

function buildWebSocketUrl(path) {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${protocol}//${window.location.host}${path}`;
}

function sendEventMessage(payload) {
  if (eventSocket && eventSocket.readyState === WebSocket.OPEN) {
    eventSocket.send(JSON.stringify({
      ...payload,
      from: myHostname,
      timestamp: Date.now() / 1000,
    }));
  }
}

function handleViewAdjustMessage(viewer, payload) {
  const target = payload.target || payload.client_name || myHostname;
  if (target !== myHostname && target !== 'all') {
    return;
  }

  switch (payload.order) {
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
    case 'camera_position': move_to_camera_position(viewer, myHostname); break;
    default: console.warn('未知视角指令:', payload.order);
  }
  capture_send_image(viewer);
}

function connectEventSocket(viewer) {
  let closed = false;
  let retryTimer = null;

  const connect = () => {
    eventSocket = new WebSocket(buildWebSocketUrl('/ws/events'));
    eventSocket.onopen = () => {
      sendEventMessage({
        type: 'frontend_register',
        client_name: myHostname,
      });
    };
    eventSocket.onmessage = (event) => {
      try {
        const payload = JSON.parse(event.data);
        if (payload.type === 'frontend_register' && payload.client_name) {
          websocketClientNameList.add(payload.client_name);
          return;
        }
        if (payload.type === 'register_request') {
          sendEventMessage({type: 'frontend_register', client_name: myHostname});
          return;
        }
        if (payload.type === 'view_adjust') {
          handleViewAdjustMessage(viewer, payload);
        }
      } catch (error) {
        console.warn('WebSocket事件解析失败:', error);
      }
    };
    eventSocket.onclose = () => {
      if (!closed) {
        retryTimer = window.setTimeout(connect, 1000);
      }
    };
    eventSocket.onerror = () => eventSocket.close();
  };

  connect();

  return () => {
    closed = true;
    if (retryTimer) {
      window.clearTimeout(retryTimer);
    }
    if (eventSocket) {
      eventSocket.close();
      eventSocket = null;
    }
  };
}

function connectRealtimeSocket(path, onPayload, onConnectedChange) {
  let closed = false;
  let socket = null;
  let retryTimer = null;

  const connect = () => {
    socket = new WebSocket(buildWebSocketUrl(path));
    socket.onopen = () => onConnectedChange(true);
    socket.onmessage = (event) => {
      try {
        onPayload(JSON.parse(event.data));
      } catch (error) {
        console.warn('实时数据解析失败:', error);
      }
    };
    socket.onclose = () => {
      onConnectedChange(false);
      if (!closed) {
        retryTimer = window.setTimeout(connect, 1000);
      }
    };
    socket.onerror = () => socket.close();
  };

  connect();

  return () => {
    closed = true;
    if (retryTimer) {
      window.clearTimeout(retryTimer);
    }
    if (socket) {
      socket.close();
    }
  };
}

function formatTime(timestamp) {
  if (!timestamp) {
    return '-';
  }
  return new Date(timestamp * 1000).toLocaleTimeString();
}

function formatPosition(position) {
  return Array.isArray(position) ? position.join(', ') : '-';
}

function formatDatabasePosition(record) {
  if (!record) {
    return '-';
  }
  return `${Number(record.position_x).toFixed(4)}, ${Number(record.position_y).toFixed(4)}`;
}

function frameByCamera(cameraId) {
  return videoFrames.value.find((frame) => frame.camera_id === cameraId);
}

function resetMapView(viewer) {
  viewer.camera.setView({
    destination: position,
    orientation: {
      heading: Cesium.Math.toRadians(0),
      pitch: Cesium.Math.toRadians(-90),
      roll: 0
    }
  });
}

async function refreshDatabaseRecords() {
  try {
    const response = await fetch('/api/vehicles');
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }
    databasePayload.value = await response.json();
    databaseConnected.value = true;
  } catch (error) {
    databaseConnected.value = false;
    console.warn('数据库车辆记录读取失败:', error);
  }
}

function getVehicleRatio(item) {
  if (Array.isArray(item?.position) && item.position.length >= 2) {
    return [Number(item.position[0]), Number(item.position[1])];
  }
  return null;
}

function getStableTruckKey(item) {
  if (!item) {
    return null;
  }

  const cameraId = item.camera_id ?? item.cameraId;
  const trackId = item.track_id ?? item.trackId;
  if (cameraId !== undefined && cameraId !== null && trackId !== undefined && trackId !== null) {
    const trackKey = `${cameraId}:${trackId}`;
    const vehicleId = item.vehicle_id ? String(item.vehicle_id) : null;

    // 同一个摄像头本地track在ReID合并前后可能更换vehicle_id。
    // 前端实体必须优先跟随camera_id:track_id，不能因为vehicle_id变化而删除重建。
    if (!trackEntityKeyMap[trackKey]) {
      trackEntityKeyMap[trackKey] = vehicleId || `track:${trackKey}`;
    }
    return trackEntityKeyMap[trackKey];
  }

  return item.vehicle_id ? String(item.vehicle_id) : null;
}

function selectLatestVehiclePositions(items) {
  const latestByTruckKey = new Map();
  const now = Date.now() / 1000;
  for (const item of items) {
    const truckKey = getStableTruckKey(item);
    if (!truckKey) {
      continue;
    }

    const timestamp = Number(item.timestamp);
    if (!Number.isFinite(timestamp) || now - timestamp > ACTIVE_POSITION_MAX_AGE_SECONDS) {
      continue;
    }

    const existing = latestByTruckKey.get(truckKey);
    if (!existing || timestamp > Number(existing.timestamp)) {
      latestByTruckKey.set(truckKey, {...item, __truckKey: truckKey});
    }
  }
  return Array.from(latestByTruckKey.values());
}

function getRenderablePositions() {
  return selectLatestVehiclePositions(positions.value);
}

function createProjectionViewer(cameraId, cameraParams) {
  const container = document.createElement('div');
  container.id = `projectionCamera${cameraId}`;
  container.setAttribute('aria-hidden', 'true');
  Object.assign(container.style, {
    height: `${cameraParams.clientHeight}px`,
    left: '-10000px',
    opacity: '0',
    pointerEvents: 'none',
    position: 'fixed',
    top: '-10000px',
    width: `${cameraParams.clientWidth}px`,
  });
  document.body.appendChild(container);

  const viewer = new Cesium.Viewer(container, {
    animation: false,
    baseLayerPicker: false,
    fullscreenButton: false,
    geocoder: false,
    homeButton: false,
    infoBox: false,
    navigationHelpButton: false,
    sceneModePicker: false,
    timeline: false,
  });
  viewer.cesiumWidget.creditContainer.style.display = 'none';
  viewer.camera.setView({
    destination: cameraParams.position,
    orientation: {
      heading: cameraParams.heading,
      pitch: cameraParams.pitch,
      roll: cameraParams.roll,
    }
  });

  return {container, viewer};
}

function getProjectionViewer(cameraId) {
  if (!cameraProjectionViewers[cameraId]) {
    cameraProjectionViewers[cameraId] = createProjectionViewer(cameraId, CAMERA_VIEW_PARAMS[cameraId]);
  }
  return cameraProjectionViewers[cameraId].viewer;
}

function destroyProjectionViewers() {
  Object.values(cameraProjectionViewers).forEach(({container, viewer}) => {
    viewer.destroy();
    container.remove();
  });
  cameraProjectionViewers = {};
}

function projectRatioFromCamera(cameraId, ratio) {
  const cameraParams = CAMERA_VIEW_PARAMS[cameraId];
  const projectionViewer = getProjectionViewer(cameraId);
  const [xRatio, yRatio] = ratio;
  const screenPosition = new Cesium.Cartesian2(
      cameraParams.clientWidth * Math.min(1, Math.max(0, xRatio)),
      cameraParams.clientHeight * Math.min(1, Math.max(0, yRatio))
  );
  const pickRay = projectionViewer.camera.getPickRay(screenPosition);
  return projectionViewer.scene.globe.pick(pickRay, projectionViewer.scene);
}

function vehiclePositionToCartesian(viewer, item) {
  const ratio = getVehicleRatio(item);
  if (!viewer || !ratio) {
    return null;
  }

  const [xRatio, yRatio] = ratio;
  if (!Number.isFinite(xRatio) || !Number.isFinite(yRatio)) {
    return null;
  }

  const cameraParams = CAMERA_VIEW_PARAMS[Number(item.camera_id)];
  if (cameraParams) {
    return projectRatioFromCamera(Number(item.camera_id), ratio);
  }

  return null;
}

function cancelTruckAnimation(truckKey) {
  if (truckAnimations[truckKey]) {
    cancelAnimationFrame(truckAnimations[truckKey]);
    delete truckAnimations[truckKey];
  }
}

function cleanupStaleTruckEntities(viewer) {
  if (!viewer) {
    return;
  }

  const now = Date.now() / 1000;
  for (const [truckKey, truck] of Object.entries(trucks)) {
    const lastSeenAt = Number(truckLastSeenAt[truckKey] || 0);
    if (lastSeenAt > 0 && now - lastSeenAt <= TRUCK_ENTITY_STALE_SECONDS) {
      continue;
    }

    cancelTruckAnimation(truckKey);
    viewer.entities.remove(truck);
    delete trucks[truckKey];
    delete truckLastSeenAt[truckKey];
  }

  const validTrackedEntityNames = new Set(
      Object.keys(trucks).map((truckKey) => `${TRUCK_ENTITY_PREFIX}${truckKey}`)
  );
  viewer.entities.values
      .filter((entity) => typeof entity.name === 'string' && entity.name.startsWith(TRUCK_ENTITY_PREFIX))
      .forEach((entity) => {
        if (!validTrackedEntityNames.has(entity.name)) {
          viewer.entities.remove(entity);
        }
      });
}

function syncTruckEntitiesWithPositions(items) {
  const viewer = cesiumViewer;
  if (!viewer) {
    return;
  }

  const now = Date.now() / 1000;
  for (const item of items) {
    const truckKey = item.__truckKey || getStableTruckKey(item);
    if (!truckKey) {
      continue;
    }

    const nextPosition = vehiclePositionToCartesian(viewer, item);
    if (!nextPosition) {
      continue;
    }

    truckLastSeenAt[truckKey] = now;
    create_use_TruckEntity(viewer, truckKey, nextPosition, item);
  }

  // 这里不能因为本轮WebSocket数据里没有某辆车就立刻remove。
  // ReID/Redis/WebSocket存在1~2秒延迟时，立即删除会导致模型整体闪烁消失。
  cleanupStaleTruckEntities(viewer);
}

function focusVehiclesOnMap(items = positions.value) {
  const viewer = cesiumViewer;
  if (!viewer) {
    return;
  }

  const vehiclePoints = items
      .map((item) => vehiclePositionToCartesian(viewer, item))
      .filter(Boolean);

  if (vehiclePoints.length === 0) {
    vehiclePoints.push(...Object.values(trucks)
      .map((truck) => truck.position?.getValue(Cesium.JulianDate.now()))
      .filter(Boolean));
  }

  if (vehiclePoints.length === 0) {
    resetMapView(viewer);
    return;
  }

  const boundingSphere = Cesium.BoundingSphere.fromPoints(vehiclePoints);
  const center = Cesium.Cartographic.fromCartesian(boundingSphere.center);
  const height = Math.max(boundingSphere.radius * 3, 500);

  // 直接来到车辆区域上方，避免包围球倾斜飞行导致视角漂移。
  viewer.camera.setView({
    destination: Cesium.Cartesian3.fromRadians(
        center.longitude,
        center.latitude,
        height
    ),
    orientation: {
      heading: Cesium.Math.toRadians(0),
      pitch: Cesium.Math.toRadians(-90),
      roll: 0
    }
  });
}

function switchToMap() {
  currentPanel.value = 'map';
  const viewer = cesiumViewer;
  if (!viewer) {
    return;
  }

  // 先回到稳定的俯视视角，再按当前实时位置生成车辆点，避免用倾斜视角换算导致聚焦失败。
  resetMapView(viewer);
  requestAnimationFrame(() => {
    requestAnimationFrame(() => {
      const renderablePositions = getRenderablePositions();
      syncTruckEntitiesWithPositions(renderablePositions);
      focusVehiclesOnMap(renderablePositions);
    });
  });
}

watch(positions, () => {
  syncTruckEntitiesWithPositions(getRenderablePositions());
}, {deep: true});

onMounted(async () => {
  realtimeSockets.push(
    connectRealtimeSocket(
      '/ws/positions',
      (payload) => { positionsPayload.value = payload; },
      (connected) => { positionsConnected.value = connected; }
    ),
    connectRealtimeSocket(
      '/ws/video',
      (payload) => { videoPayload.value = payload; },
      (connected) => { videoConnected.value = connected; }
    )
  );
  await refreshDatabaseRecords();
  databaseRefreshTimer = window.setInterval(refreshDatabaseRecords, 5000);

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
  cesiumViewer = viewer;
  realtimeSockets.push(connectEventSocket(viewer));
  mapRenderCleanupTimer = window.setInterval(() => {
    cleanupStaleTruckEntities(viewer);
  }, 1000);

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
      capture_send_image(viewer);
    }
  });

});

onUnmounted(() => {
  realtimeSockets.forEach((closeSocket) => closeSocket());
  realtimeSockets.length = 0;
  if (databaseRefreshTimer) {
    window.clearInterval(databaseRefreshTimer);
    databaseRefreshTimer = null;
  }
  if (mapRenderCleanupTimer) {
    window.clearInterval(mapRenderCleanupTimer);
    mapRenderCleanupTimer = null;
  }
  Object.keys(truckAnimations).forEach(cancelTruckAnimation);
  truckAnimations = {};
  truckLastSeenAt = {};
  trackEntityKeyMap = {};
  trucks = {};
  cesiumViewer = null;
  destroyProjectionViewers();
});


// 功能函数区域

function getEntityCurrentPosition(entity) {
  if (!entity?.position) {
    return null;
  }
  if (typeof entity.position.getValue === 'function') {
    return entity.position.getValue(Cesium.JulianDate.now());
  }
  return entity.position;
}

function getTruckLabelText(truckKey, item) {
  const vehicleId = item?.vehicle_id ? String(item.vehicle_id) : String(truckKey);
  const cameraId = item?.camera_id ?? '-';
  const trackId = item?.track_id ?? '-';
  return `${vehicleId} | C${cameraId} T${trackId}`;
}

function create_use_TruckEntity(viewer, truckName, nextPosition, item = null) {
  const labelText = getTruckLabelText(truckName, item);

  // 检查是否已存在同名卡车
  if (trucks[truckName]) {
    const truck = trucks[truckName];
    if (truck.label) {
      truck.label.text = labelText;
    }

    const currentPosition = getEntityCurrentPosition(truck);
    if (!currentPosition) {
      truck.position = nextPosition;
      return 0;
    }

    const distance = Cesium.Cartesian3.distance(currentPosition, nextPosition);
    if (!Number.isFinite(distance) || distance < MIN_MOVE_DISTANCE_METERS) {
      return 0;
    }

    updateTruckOrientation(truck, currentPosition, nextPosition);
    smoothMoveToPosition(truck, currentPosition, nextPosition, truckName);
    return 0;
  }
  // 创建卡车实体
  const truck = viewer.entities.add({
    name: `${TRUCK_ENTITY_PREFIX}${truckName}`,
    position: nextPosition,
    model: {
      uri: '/Model/truck_yes.glb',
      minimumPixelSize: 0.5,
      scale: TRUCK_MODEL_SCALE,
      silhouetteSize: 1,
      silhouetteColor: Cesium.Color.RED,
      distanceDisplayCondition: new Cesium.DistanceDisplayCondition(0, 4000),
    },
    label: {
      text: labelText,
      font: '13px sans-serif',
      fillColor: Cesium.Color.WHITE,
      outlineColor: Cesium.Color.BLACK,
      outlineWidth: 3,
      style: Cesium.LabelStyle.FILL_AND_OUTLINE,
      verticalOrigin: Cesium.VerticalOrigin.BOTTOM,
      pixelOffset: new Cesium.Cartesian2(0, -28),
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
  }
  console.log(`已移动到 ${myHostname} 位置，使用保存的朝向参数`);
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

// 平滑移动函数：新位置到来时取消旧动画，避免车辆抖动/闪烁/跳帧。
function smoothMoveToPosition(truck, currentPosition, nextPosition, truckKey) {
  if (!truck || !currentPosition || !nextPosition || !truckKey) {
    return;
  }

  cancelTruckAnimation(truckKey);

  const startTime = performance.now();
  const duration = MOVE_ANIMATION_DURATION_MS;

  const startCartographic = Cesium.Cartographic.fromCartesian(currentPosition);
  const endCartographic = Cesium.Cartographic.fromCartesian(nextPosition);

  function animate(now) {
    const elapsed = now - startTime;
    const progress = Math.min(elapsed / duration, 1.0);
    const easedProgress = progress * progress * (3 - 2 * progress);

    const currentLongitude = Cesium.Math.lerp(
        startCartographic.longitude,
        endCartographic.longitude,
        easedProgress
    );
    const currentLatitude = Cesium.Math.lerp(
        startCartographic.latitude,
        endCartographic.latitude,
        easedProgress
    );
    const currentHeight = Cesium.Math.lerp(
        startCartographic.height,
        endCartographic.height,
        easedProgress
    );

    truck.position = Cesium.Cartesian3.fromRadians(
        currentLongitude,
        currentLatitude,
        currentHeight
    );

    if (progress < 1.0) {
      truckAnimations[truckKey] = requestAnimationFrame(animate);
    } else {
      truck.position = nextPosition;
      delete truckAnimations[truckKey];
    }
  }

  truckAnimations[truckKey] = requestAnimationFrame(animate);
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


function capture_send_image(viewer) {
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

      const imageData = dataUrl.split(',')[1];
      sendEventMessage({
        type: 'view_screenshot',
        image: imageData,
        captured_at: new Date().toISOString(),
      });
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
  <div class="appShell">
    <div id="cesiumContainer" ref="cesiumContainer"></div>

    <section class="monitorOverlay">
      <header :class="['monitorHeader', { minimized: isControlsMinimized }]">
        <div class="monitorTitle">
          <h1>MCMOT 实时监控</h1>
          <p v-if="!isControlsMinimized">统一展示三维地图、车辆位置和识别画面。</p>
        </div>
        <nav v-if="!isControlsMinimized" class="panelTabs">
          <button :class="{ active: currentPanel === 'map' }" @click="switchToMap()">地图</button>
          <button :class="{ active: currentPanel === 'positions' }" @click="currentPanel = 'positions'">实时位置</button>
          <button :class="{ active: currentPanel === 'database' }" @click="currentPanel = 'database'">数据库</button>
          <button :class="{ active: currentPanel === 'video' }" @click="currentPanel = 'video'">实时视频</button>
        </nav>
        <button
          class="windowButton"
          type="button"
          :title="isControlsMinimized ? '展开功能面板' : '最小化功能面板'"
          @click="isControlsMinimized = !isControlsMinimized"
        >
          {{ isControlsMinimized ? '展开' : '最小化' }}
        </button>
      </header>

      <div v-if="!isControlsMinimized && currentPanel === 'map' && showMapHint" class="hintPanel">
        <button class="closeButton" type="button" title="关闭提示" @click="showMapHint = false">关闭</button>
        <strong>地图模式</strong>
        <span>车辆点位由 WebSocket 位置数据驱动，实时数据连接状态：{{ positionsConnected ? '已连接' : '连接中' }}</span>
      </div>

      <div v-else-if="!isControlsMinimized && currentPanel === 'positions'" class="dataPanel">
        <div class="panelTitle">
          <h2>实时位置</h2>
          <span :class="['statusDot', positionsConnected ? 'ok' : 'bad']">
            {{ positionsConnected ? '已连接' : '连接中' }}
          </span>
        </div>
        <div class="tableWrap">
          <table>
            <thead>
            <tr>
              <th>车辆编号</th>
              <th>摄像头</th>
              <th>轨迹编号</th>
              <th>是否已匹配</th>
              <th>视频坐标</th>
              <th>地图坐标</th>
              <th>更新时间</th>
            </tr>
            </thead>
            <tbody>
            <tr v-if="positions.length === 0">
              <td colspan="7" class="emptyCell">等待车辆位置数据...</td>
            </tr>
            <tr v-for="item in positions" :key="`${item.vehicle_id}-${item.camera_id}-${item.track_id}`">
              <td>{{ item.vehicle_id }}</td>
              <td>摄像头 {{ item.camera_id }}</td>
              <td>{{ item.track_id }}</td>
              <td>{{ item.has_matched ? '已匹配' : '未匹配' }}</td>
              <td>{{ formatPosition(item.position) }}</td>
              <td>{{ item.map_position ? `${item.map_position.x}, ${item.map_position.y}` : '-' }}</td>
              <td>{{ formatTime(item.timestamp) }}</td>
            </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div v-else-if="!isControlsMinimized && currentPanel === 'database'" class="dataPanel">
        <div class="panelTitle">
          <h2>数据库</h2>
          <span :class="['statusDot', databaseConnected ? 'ok' : 'bad']">
            {{ databaseConnected ? '已连接' : '连接中' }}
          </span>
        </div>
        <div class="tableWrap">
          <table>
            <thead>
            <tr>
              <th>全局编号</th>
              <th>摄像头</th>
              <th>位置</th>
              <th>首次出现</th>
              <th>最后更新</th>
            </tr>
            </thead>
            <tbody>
            <tr v-if="databaseRecords.length === 0">
              <td colspan="5" class="emptyCell">等待数据库车辆记录...</td>
            </tr>
            <tr v-for="item in databaseRecords" :key="item.global_id">
              <td>{{ item.global_id }}</td>
              <td>摄像头 {{ item.camera_id }}</td>
              <td>{{ formatDatabasePosition(item) }}</td>
              <td>{{ formatTime(item.first_seen) }}</td>
              <td>{{ formatTime(item.last_updated) }}</td>
            </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div v-else-if="!isControlsMinimized && currentPanel === 'video'" class="dataPanel widePanel">
        <div class="panelTitle">
          <h2>实时视频</h2>
          <span :class="['statusDot', videoConnected ? 'ok' : 'bad']">
            {{ videoConnected ? '已连接' : '连接中' }}
          </span>
        </div>
        <div class="videoGrid">
          <article v-for="cameraId in [1, 2, 3]" :key="cameraId" class="cameraCard">
            <div class="cameraTitle">
              <span>摄像头 {{ cameraId }}</span>
              <span>{{ frameByCamera(cameraId) ? formatTime(frameByCamera(cameraId).timestamp) : '等待画面' }}</span>
            </div>
            <img
              v-if="frameByCamera(cameraId)?.image"
              :src="`data:image/jpeg;base64,${frameByCamera(cameraId).image}`"
              :alt="`摄像头 ${cameraId}`"
            >
            <div v-else class="placeholder">等待视频帧...</div>
            <div class="cameraMeta">
              <span>帧号：{{ frameByCamera(cameraId)?.frame_count ?? '-' }}</span>
              <span>跟踪目标：{{ frameByCamera(cameraId)?.active_track_count ?? '-' }}</span>
            </div>
          </article>
        </div>
      </div>
    </section>
  </div>
</template>

<style>
* {
  margin: 0;
  padding: 0;
  box-sizing: border-box;
}

html, body, #app {
  width: 100%;
  height: 100%;
  overflow: hidden;
}

.appShell {
  background: #020617;
  color: #e5e7eb;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  height: 100vh;
  position: relative;
  width: 100vw;
}

#cesiumContainer {
  width: 100vw;
  height: 100vh;
  position: absolute;
  top: 0;
  left: 0;
}

.monitorOverlay {
  left: 20px;
  max-width: calc(100vw - 40px);
  pointer-events: none;
  position: absolute;
  right: 20px;
  top: 20px;
  z-index: 10;
}

.monitorHeader,
.dataPanel,
.hintPanel {
  backdrop-filter: blur(12px);
  background: rgba(15, 23, 42, 0.88);
  border: 1px solid rgba(148, 163, 184, 0.28);
  box-shadow: 0 18px 50px rgba(15, 23, 42, 0.35);
  pointer-events: auto;
}

.monitorHeader {
  align-items: center;
  border-radius: 18px;
  display: flex;
  gap: 18px;
  justify-content: space-between;
  padding: 16px 18px;
  position: relative;
  transition: width 0.2s ease, padding 0.2s ease;
}

.monitorHeader.minimized {
  display: inline-flex;
  min-width: 260px;
  padding: 12px 14px;
}

.monitorHeader h1 {
  font-size: 24px;
  font-weight: 800;
  line-height: 1.2;
}

.monitorHeader.minimized h1 {
  font-size: 18px;
}

.monitorTitle {
  padding-right: 8px;
}

.monitorHeader p,
.hintPanel span {
  color: #cbd5e1;
  margin-top: 4px;
}

.panelTabs {
  display: flex;
  gap: 10px;
}

.panelTabs button {
  background: #1e293b;
  border: 1px solid #334155;
  border-radius: 10px;
  color: #e5e7eb;
  cursor: pointer;
  font-size: 14px;
  padding: 9px 14px;
}

.panelTabs button.active {
  background: #2563eb;
  border-color: #60a5fa;
}

.windowButton,
.closeButton {
  background: rgba(30, 41, 59, 0.92);
  border: 1px solid #475569;
  border-radius: 999px;
  color: #e5e7eb;
  cursor: pointer;
  font-size: 13px;
  line-height: 1;
  padding: 8px 12px;
}

.windowButton {
  align-self: flex-start;
  flex: none;
}

.closeButton {
  position: absolute;
  right: 12px;
  top: 12px;
}

.windowButton:hover,
.closeButton:hover {
  background: #334155;
  border-color: #94a3b8;
}

.hintPanel,
.dataPanel {
  border-radius: 18px;
  margin-top: 14px;
  padding: 18px;
}

.hintPanel {
  display: inline-flex;
  flex-direction: column;
  min-width: 320px;
  padding-right: 76px;
  position: relative;
}

.dataPanel {
  max-height: calc(100vh - 140px);
  overflow: auto;
}

.widePanel {
  max-width: 1280px;
}

.panelTitle,
.cameraTitle,
.cameraMeta {
  align-items: center;
  display: flex;
  justify-content: space-between;
  gap: 12px;
}

.panelTitle {
  margin-bottom: 16px;
}

.panelTitle h2 {
  font-size: 20px;
  font-weight: 800;
}

.statusDot {
  border: 1px solid #334155;
  border-radius: 999px;
  padding: 6px 10px;
}

.statusDot.ok {
  color: #22c55e;
}

.statusDot.bad {
  color: #f97316;
}

.tableWrap {
  overflow-x: auto;
}

table {
  border-collapse: collapse;
  width: 100%;
}

th,
td {
  border-bottom: 1px solid rgba(148, 163, 184, 0.2);
  padding: 11px 12px;
  text-align: left;
  white-space: nowrap;
}

th {
  color: #93c5fd;
  font-weight: 800;
}

.emptyCell {
  color: #94a3b8;
  text-align: center;
}

.videoGrid {
  display: grid;
  gap: 16px;
  grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
}

.cameraCard {
  background: rgba(2, 6, 23, 0.76);
  border: 1px solid rgba(148, 163, 184, 0.2);
  border-radius: 14px;
  overflow: hidden;
}

.cameraTitle,
.cameraMeta {
  color: #cbd5e1;
  padding: 12px;
}

.cameraTitle {
  font-weight: 800;
}

.cameraMeta {
  color: #94a3b8;
  font-size: 13px;
}

.cameraCard img {
  background: #020617;
  display: block;
  width: 100%;
}

.placeholder {
  align-items: center;
  background: #020617;
  color: #64748b;
  display: flex;
  height: 240px;
  justify-content: center;
}

@media (max-width: 760px) {
  .monitorHeader {
    align-items: stretch;
    flex-direction: column;
  }

  .monitorHeader.minimized {
    align-items: center;
    flex-direction: row;
  }

  .panelTabs {
    width: 100%;
  }

  .panelTabs button {
    flex: 1;
  }
}

</style>
