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
let mapRenderCleanupTimer = null;
let mapResizeHandler = null;
let truckAnimations = {}; // 存储每辆车当前的移动动画，避免多个动画叠加
let truckLastSeenAt = {}; // 记录每辆车最后一次收到有效位置的时间
let trackEntityKeyMap = {}; // camera_id:track_id -> 稳定实体ID，避免ReID换全局ID时实体闪烁
let trackRenderedKeyMap = {}; // camera_id:track_id -> 当前实际渲染的模型key
let websocketClientNameList = new Set(); // 存储已存在的客户端名
const availableCameraIds = [1, 2, 3];
let myHostname = 'frontend-map'; // 当前地图前端客户端名
let trucks = {};
const WEBSOCKET_BASE_URL = import.meta.env.VITE_MCMOT_WS_URL || 'ws://localhost:8000'; // 存储所有卡车实体，以名字为键

const CAMERA_VIEW_PARAMS = {
  1: {
    position: new Cesium.Cartesian3(-2836301.286093399, 4647690.0104400115, 3310799.1609889995),
    heading: 5.53364617786476,
    pitch: -0.22347198210732655,
    roll: 2.3749263684536004e-06,
    clientWidth: 1395,
    clientHeight: 758,
  },
  2: {
    position: new Cesium.Cartesian3(-2836045.033232097, 4647777.846751322, 3310897.1606493755),
    heading: 0.8909630437807445,
    pitch: -0.10778701474816121,
    roll: 6.890939818759989e-08,
    clientWidth: 1395,
    clientHeight: 758,
  },
  3: {
    position: new Cesium.Cartesian3(-2835442.507008039, 4647923.119255046, 3311226.9642638704),
    heading: 2.0038771222846847,
    pitch: -0.09833090448757309,
    roll: 6.282197708580045,
    clientWidth: 1073,
    clientHeight: 758,
  },
};
const ACTIVE_POSITION_MAX_AGE_SECONDS = 10; // 后端/ReID偶发延迟时不立即丢弃车辆
const TRUCK_ENTITY_STALE_SECONDS = 60; // 超过该时间仍无任何位置更新才删除模型
const MOVE_ANIMATION_DURATION_MS = 800;
const MIN_MOVE_DISTANCE_METERS = 0.3;
const TRUCK_MODEL_SCALE = 0.18;
const TRUCK_ENTITY_PREFIX = 'tracked_vehicle:';
const SPATIAL_HANDOFF_ENABLED = true;
const SPATIAL_HANDOFF_DISTANCE_METERS = 35;
const SPATIAL_HANDOFF_SOURCE_CAMERA = 2;
const SPATIAL_HANDOFF_TARGET_CAMERA = 1;

const positionsPayload = ref(null);
const positionsConnected = ref(false);
const realtimeSockets = [];
let spatialHandoffAliasMap = {};

const positions = computed(() => positionsPayload.value?.data ?? []);

function buildWebSocketUrl(path) {
  return `${WEBSOCKET_BASE_URL.replace(/\/$/, '')}${path}`;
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

function getAdjustCameraId(payload) {
  const explicitCameraId = Number(payload?.camera_id ?? payload?.cameraId);
  if (availableCameraIds.includes(explicitCameraId)) {
    return explicitCameraId;
  }

  const target = String(payload?.target || payload?.client_name || '');
  const match = target.match(/^camera([1-3])$/);
  return match ? Number(match[1]) : null;
}

function getCameraStorageName(cameraIdOrName) {
  const cameraId = Number(cameraIdOrName);
  if (availableCameraIds.includes(cameraId)) {
    return `camera${cameraId}`;
  }
  return String(cameraIdOrName || 'camera1');
}

function handleViewAdjustMessage(viewer, payload) {
  const target = payload.target || payload.client_name || myHostname;
  const cameraId = getAdjustCameraId(payload);
  if (target !== myHostname && target !== 'frontend' && target !== 'all' && !cameraId) {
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
    case 'camera_focus_saved': focus_saved_camera(viewer, cameraId || 1); break;
    case 'camera_save_position': update_camera_info(viewer, cameraId || 1); break;
    case 'camera_reset': update_camera_info(viewer, cameraId || 1); break;
    case 'camera_position': focus_saved_camera(viewer, cameraId || 1); break;
    case 'camera_get_params': send_camera_params(viewer, cameraId || 1); break;
    default: console.warn('未知视角指令:', payload.order);
  }
  capture_send_image(viewer);
}

function connectEventSocket(viewer) {
  let closed = false;
  let retryTimer = null;

  const connect = () => {
    eventSocket = new WebSocket(buildWebSocketUrl('/ws'));
    eventSocket.onopen = () => {
      positionsConnected.value = true;
      sendEventMessage({
        type: 'frontend_register',
        client_name: myHostname,
        available_cameras: availableCameraIds,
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
          sendEventMessage({
            type: 'frontend_register',
            client_name: myHostname,
            available_cameras: availableCameraIds,
          });
          return;
        }
        if (payload.type === 'view_adjust') {
          handleViewAdjustMessage(viewer, payload);
          return;
        }
        if (payload.type === 'mcmot_backend_snapshot') {
          positionsPayload.value = normalizeBackendSnapshot(payload);
        }
      } catch (error) {
        console.warn('WebSocket事件解析失败:', error);
      }
    };
    eventSocket.onclose = () => {
      positionsConnected.value = false;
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

function formatTime(timestamp) {
  if (!timestamp) {
    return '-';
  }
  return new Date(timestamp * 1000).toLocaleTimeString();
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

function normalizeBackendSnapshot(payload) {
  if (Array.isArray(payload.data)) {
    return payload;
  }

  const now = Number(payload.timestamp) || Date.now() / 1000;
  const sourceItems = Array.isArray(payload.vehicles) && payload.vehicles.length > 0
      ? payload.vehicles
      : (payload.tracks || []);

  return {
    type: 'positions',
    timestamp: now,
    data: sourceItems.map((item) => ({
      vehicle_id: item.vehicle_id || item.global_id,
      entity_key: item.entity_key || item.vehicle_id || item.global_id,
      camera_id: item.camera_id,
      track_id: item.track_id,
      position: item.position,
      identity_status: item.identity_status || item.usage_status,
      timestamp: Number(item.timestamp) || now,
    })),
  };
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

  const entityKey = item.entity_key || item.vehicle_id;
  if (entityKey && entityKey !== '-') {
    return String(entityKey);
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

    const timestamp = Number(item.timestamp ?? now);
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

function getCameraId(item) {
  const cameraId = Number(item?.camera_id ?? item?.cameraId);
  return Number.isFinite(cameraId) ? cameraId : null;
}

function removeTruckEntityByKey(viewer, truckKey) {
  if (!viewer || !truckKey || !trucks[truckKey]) {
    return;
  }
  cancelTruckAnimation(truckKey);
  viewer.entities.remove(trucks[truckKey]);
  delete trucks[truckKey];
  delete truckLastSeenAt[truckKey];
}

function resolveSpatialHandoffs(viewer, items) {
  if (!SPATIAL_HANDOFF_ENABLED || !viewer) {
    return items;
  }

  const projectedItems = items
      .map((item) => ({
        item,
        truckKey: item.__truckKey || getStableTruckKey(item),
        cameraId: getCameraId(item),
        cartesian: vehiclePositionToCartesian(viewer, item),
      }))
      .filter((entry) => entry.truckKey && entry.cameraId && entry.cartesian);

  const sourceEntries = projectedItems.filter((entry) => entry.cameraId === SPATIAL_HANDOFF_SOURCE_CAMERA);
  const targetEntries = projectedItems.filter((entry) => entry.cameraId === SPATIAL_HANDOFF_TARGET_CAMERA);
  const consumedTargetKeys = new Set();
  const sourceAliasByKey = new Map();
  const aliasTargetKeys = new Set(Object.values(spatialHandoffAliasMap));

  for (const source of sourceEntries) {
    const existingAlias = spatialHandoffAliasMap[source.truckKey];
    if (existingAlias) {
      sourceAliasByKey.set(source.truckKey, existingAlias);
      consumedTargetKeys.add(existingAlias);
      aliasTargetKeys.add(existingAlias);
      continue;
    }

    let bestTarget = null;
    let bestDistance = Infinity;
    for (const target of targetEntries) {
      if (consumedTargetKeys.has(target.truckKey)) {
        continue;
      }
      const distance = Cesium.Cartesian3.distance(source.cartesian, target.cartesian);
      if (distance < bestDistance) {
        bestDistance = distance;
        bestTarget = target;
      }
    }

    if (bestTarget && bestDistance <= SPATIAL_HANDOFF_DISTANCE_METERS) {
      spatialHandoffAliasMap[source.truckKey] = bestTarget.truckKey;
      sourceAliasByKey.set(source.truckKey, bestTarget.truckKey);
      consumedTargetKeys.add(bestTarget.truckKey);
      aliasTargetKeys.add(bestTarget.truckKey);
      removeTruckEntityByKey(viewer, source.truckKey);
    }
  }

  return items
      .filter((item) => {
        const truckKey = item.__truckKey || getStableTruckKey(item);
        const cameraId = getCameraId(item);
        if (cameraId === SPATIAL_HANDOFF_TARGET_CAMERA && aliasTargetKeys.has(truckKey)) {
          return false;
        }
        return true;
      })
      .map((item) => {
        const truckKey = item.__truckKey || getStableTruckKey(item);
        const aliasKey = sourceAliasByKey.get(truckKey) || spatialHandoffAliasMap[truckKey];
        if (!aliasKey) {
          return item;
        }
        return {
          ...item,
          __truckKey: aliasKey,
          entity_key: aliasKey,
          identity_status: item.identity_status || '经过距离约束接管已有模型',
        };
      });
}

function getRenderablePositions() {
  return resolveSpatialHandoffs(cesiumViewer, selectLatestVehiclePositions(positions.value));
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
  const renderItems = items.map((item) => ({
    item,
    truckKey: item.__truckKey || getStableTruckKey(item),
    trackKey: (
      item.camera_id !== undefined && item.camera_id !== null
      && item.track_id !== undefined && item.track_id !== null
    ) ? `${item.camera_id}:${item.track_id}` : null,
  }));
  const currentTruckKeys = new Set(renderItems.map((entry) => entry.truckKey).filter(Boolean));

  for (const entry of renderItems) {
    if (!entry.trackKey || !entry.truckKey) {
      continue;
    }

    const previousTruckKey = trackRenderedKeyMap[entry.trackKey];
    if (previousTruckKey && previousTruckKey !== entry.truckKey && !currentTruckKeys.has(previousTruckKey)) {
      removeTruckEntityByKey(viewer, previousTruckKey);
    }
    trackRenderedKeyMap[entry.trackKey] = entry.truckKey;
  }

  for (const {item, truckKey} of renderItems) {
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

function refreshMapFocus() {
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
  viewer.resize();
  mapResizeHandler = () => {
    viewer.resize();
    viewer.scene.requestRender();
  };
  window.addEventListener('resize', mapResizeHandler);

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
  if (mapRenderCleanupTimer) {
    window.clearInterval(mapRenderCleanupTimer);
    mapRenderCleanupTimer = null;
  }
  if (mapResizeHandler) {
    window.removeEventListener('resize', mapResizeHandler);
    mapResizeHandler = null;
  }
  Object.keys(truckAnimations).forEach(cancelTruckAnimation);
  truckAnimations = {};
  truckLastSeenAt = {};
  trackEntityKeyMap = {};
  trackRenderedKeyMap = {};
  spatialHandoffAliasMap = {};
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
function serializeCartesian3(cartesian) {
  if (!cartesian) {
    return null;
  }
  return {
    x: cartesian.x,
    y: cartesian.y,
    z: cartesian.z,
  };
}

function build_camera_params_payload(viewer, cameraIdOrName = 1, messageType = 'camera_params') {
  const width = viewer.container.clientWidth;
  const height = viewer.container.clientHeight;
  const cameraName = getCameraStorageName(cameraIdOrName);
  const match = cameraName.match(/(\d+)$/);
  const cameraId = match ? Number(match[1]) : 1;

  return {
    type: messageType,
    client_name: myHostname,
    target: cameraName,
    camera_id: cameraId,
    cameraParams: {
      position: serializeCartesian3(viewer.camera.position),
      cameraPosition: serializeCartesian3(viewer.camera.position),
      heading: viewer.camera.heading,
      pitch: viewer.camera.pitch,
      roll: viewer.camera.roll,
      fov: viewer.camera.frustum.fov,
      near: viewer.camera.frustum.near,
      far: viewer.camera.frustum.far,
      clientWidth: width,
      clientHeight: height,
      topLeft: serializeCartesian3(viewer.scene.globe.pick(viewer.camera.getPickRay(new Cesium.Cartesian2(0, 0)), viewer.scene)),
      bottomLeft: serializeCartesian3(viewer.scene.globe.pick(viewer.camera.getPickRay(new Cesium.Cartesian2(0, height)), viewer.scene)),
      topRight: serializeCartesian3(viewer.scene.globe.pick(viewer.camera.getPickRay(new Cesium.Cartesian2(width, 0)), viewer.scene)),
      bottomRight: serializeCartesian3(viewer.scene.globe.pick(viewer.camera.getPickRay(new Cesium.Cartesian2(width, height)), viewer.scene)),
    },
  };
}

function send_camera_params(viewer, cameraIdOrName = 1, messageType = 'camera_params') {
  sendEventMessage(build_camera_params_payload(viewer, cameraIdOrName, messageType));
}

function update_camera_info(viewer, cameraIdOrName = 1) {
  const width = viewer.container.clientWidth;
  const height = viewer.container.clientHeight;
  const cameraName = getCameraStorageName(cameraIdOrName);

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
  localStorage.setItem(cameraName, JSON.stringify(dataToSave));
  send_camera_params(viewer, cameraName, 'camera_params');
  console.log(`Camera ${cameraName} params saved`);
}


//定位摄像头
function move_to_camera_position(viewer, cameraIdOrName = 1) {
  const cameraName = getCameraStorageName(cameraIdOrName);
  //使用保存的相机参数计算正确朝向
  const savedData = localStorage.getItem(cameraName);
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
  send_camera_params(viewer, cameraName, 'camera_position');
  console.log(`Restored camera ${cameraName} from saved params`);
}

function focus_saved_camera(viewer, cameraIdOrName = 1) {
  const cameraName = getCameraStorageName(cameraIdOrName);
  const cameraId = Number(cameraName.replace('camera', '')) || 1;
  const savedData = localStorage.getItem(cameraName);

  if (savedData) {
    try {
      const data = JSON.parse(savedData);
      const params = data.cameraParams;
      const positionValue = params.cameraPosition || params.position;
      const destination = new Cesium.Cartesian3(positionValue.x, positionValue.y, positionValue.z);
      viewer.camera.setView({
        destination,
        orientation: {
          heading: params.heading,
          pitch: params.pitch,
          roll: params.roll,
        },
      });
      capture_send_image(viewer);
      return;
    } catch (error) {
      console.warn('读取本地保存的摄像头参数失败，改用源码参数:', error);
    }
  }

  const sourceParams = CAMERA_VIEW_PARAMS[cameraId];
  if (!sourceParams) {
    console.warn('未找到源码中的摄像头参数:', cameraId);
    return;
  }
  viewer.camera.setView({
    destination: sourceParams.position,
    orientation: {
      heading: sourceParams.heading,
      pitch: sourceParams.pitch,
      roll: sourceParams.roll,
    },
  });
  capture_send_image(viewer);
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
        client_name: myHostname,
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
    <div class="statusBadge" :class="{ connected: positionsConnected }">
      {{ positionsConnected ? 'Backend connected' : 'Waiting for backend' }}
    </div>
  </div>
</template>

<style>
* {
  box-sizing: border-box;
  margin: 0;
  padding: 0;
}

html, body, #app {
  height: 100%;
  overflow: hidden;
  width: 100%;
}

.appShell {
  background: #020617;
  height: 100vh;
  position: relative;
  width: 100vw;
}

#cesiumContainer {
  height: 100vh;
  left: 0;
  position: absolute;
  top: 0;
  width: 100vw;
}

#cesiumContainer,
#cesiumContainer .cesium-viewer,
#cesiumContainer .cesium-viewer-cesiumWidgetContainer,
#cesiumContainer .cesium-widget,
#cesiumContainer canvas {
  height: 100% !important;
  width: 100% !important;
}

.statusBadge {
  background: rgba(15, 23, 42, 0.82);
  border: 1px solid rgba(148, 163, 184, 0.35);
  border-radius: 8px;
  color: #f97316;
  font: 13px/1.2 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  padding: 8px 10px;
  position: fixed;
  right: 14px;
  top: 14px;
  z-index: 10;
}

.statusBadge.connected {
  color: #22c55e;
}
</style>

