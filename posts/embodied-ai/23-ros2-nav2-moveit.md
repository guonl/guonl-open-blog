# ROS 2 进阶：Nav2、MoveIt 2 与实时域怎么配合

![封面：底盘导航、机械臂规划与关节控制三条数据流汇入同一条时间轴](images/23-ros2-nav2-moveit/cover.png)

*2026-12-01 · 工具链与合规*

设想你接手一台移动操作机器人：AGV（自动导引车）底盘上装一台六轴臂，任务是从货架取一个箱子放到传送带上。

仿真里跑得很顺，一次到位。搬到现场，毛病一件一件冒出来。底盘在通道口原地转了三圈才继续往前走。机械臂伸出去了三分之二，停住不动，日志里只有一行起点状态不匹配。人在旁边看 RViz，机械臂的模型比真机慢了半拍，箱子已经被放下，画面里还在半空。

三个现象看着无关，其实是一件事：系统里塞了三套节奏，它们在抢同一份时间预算。底盘每 50 毫秒算一次速度指令，全局路径每秒重算一次，代价地图每秒刷五次；机械臂的规划器在几百毫秒的量级上思考，关节控制器每 10 毫秒往外发一次位置。

每一套单独看都合理，叠在一台机器上就变成互相拖。

这篇讲的就是这三次配合：Nav2 怎么把感知变成可走的路，MoveIt 2 怎么把目标位姿变成一条带时间的轨迹，实时域怎么在两者之间保持不倒。落到包名、参数和配置文件，能对照着改自己的工程。

## 三套节奏，各自的预算

Nav2 管的是往哪走，MoveIt 2 管的是怎么够到，实时域管的是每秒上百次别迟到。三者不是三个可以随便拼的包，它们对延迟、抖动、确定性的要求完全不同。

| 环节 | 典型频率 | 单次预算 | 超时的表现 |
| --- | --- | --- | --- |
| 传感器与代价地图 | 5 到 10 Hz | 100 到 200 ms | 障碍物晚一拍进图，路径拐进刚出现的东西 |
| 全局规划 | 1 Hz | 500 ms 到 1 s | 沿旧路径走，遇阻才回头 |
| 局部控制 | 20 Hz | 50 ms | 画龙、贴墙、被判定卡住 |
| 机械臂规划 | 按需 | 百毫秒级，常设 1 s 上限 | 规划超时，任务中断 |
| 关节控制 | 100 Hz 到 1 kHz | 1 到 10 ms | 抖动、过流、跟踪误差超标 |

频率不是随意挑的。底盘 20 Hz，要在这个周期里完成一次加减速闭环；关节 100 Hz，因为减速器和负载的谐振就在那附近。规划最慢，因为它算的是未来几秒。

![三条时间轴：感知规划控制各自周期与预算，慢的一侧不允许阻塞快的一侧](images/23-ros2-nav2-moveit/fig-1.png)

*图 1：三个子系统各有自己的周期与预算，配合的关键是让慢的一侧永远不阻塞快的一侧。*

## Nav2 的代价地图：一张 0 到 255 的表

Nav2 把世界压成一张二维栅格，每个格子一个 0 到 255 的整数。0 是空地，254 是障碍，253 表示机器人中心一旦落进去就必然发生碰撞，255 表示未知。中间那一大段是“可以走但不愿意走”的软化地带。

这张表由若干层叠加而成，在 `nav2_bringup` 的示例参数里分成两套。`local_costmap` 跟着机器人滚，窗口 3 米见方、5 Hz 刷新，坐标系 `odom`。`global_costmap` 铺满整张地图、1 Hz 刷新，坐标系 `map`。

层的名字和顺序写在 `plugins` 里：

```yaml
local_costmap:
  local_costmap:
    ros__parameters:
      update_frequency: 5.0
      publish_frequency: 2.0
      global_frame: odom
      rolling_window: true
      width: 3
      height: 3
      resolution: 0.05
      robot_radius: 0.22
      plugins: ["voxel_layer", "inflation_layer"]
      voxel_layer:
        plugin: "nav2_costmap_2d::VoxelLayer"
        observation_sources: scan
        scan:
          topic: scan
          data_type: "LaserScan"
          clearing: true
          marking: true
          raytrace_max_range: 3.0
          obstacle_max_range: 2.5
      inflation_layer:
        plugin: "nav2_costmap_2d::InflationLayer"
        cost_scaling_factor: 3.0
        inflation_radius: 0.70
```

`obstacle_layer` 吃二维激光，`voxel_layer` 吃三维点或带高度的激光，`static_layer` 吃先验地图，`inflation_layer` 排在末尾做膨胀。膨胀的代价不是线性衰减，是指数：

```python
import numpy as np

LETHAL, INSCRIBED = 254, 253

def inflation_cost(d, inscribed, scaling):
    """复现 nav2_costmap_2d::InflationLayer 的代价曲线，d 是到障碍物的距离（米）"""
    if d == 0.0:
        return LETHAL
    if d <= inscribed:
        return INSCRIBED
    return int((INSCRIBED - 1) * np.exp(-scaling * (d - inscribed)))

inscribed, scaling = 0.22, 3.0
for d in [0.0, 0.22, 0.30, 0.40, 0.55, 0.70]:
    print(f"{d:.2f} m -> cost {inflation_cost(d, inscribed, scaling)}")
```

跑出来是 254、253、198、146、93、59。`cost_scaling_factor` 越大，代价掉得越快，规划器越敢贴着障碍走；越小，机器人越愿意离开墙远一点。`inflation_radius` 只是“计算到多远为止”，超出这个半径的格子归零。

这两个参数配错的症状很典型。半径设小，机器人擦着货架过，稍微偏一点就蹭上；半径设大，一米二宽的通道被两侧膨胀吃掉，规划器直接报无解。示例里机器人半径 0.22 米却给了 0.70 米的膨胀半径，原因是窄通道和门口这些地方需要更早开始避让，代价是通道宽度小于约 1.4 米时会变得很难走。

![代价地图的分层与膨胀：从静态地图到障碍标注再到指数衰减的代价场](images/23-ros2-nav2-moveit/fig-2.png)

*图 2：几层栅格叠成一张代价图，膨胀把几何距离换成规划器能读懂的软约束。*

## 行为树：Nav2 真正的中枢

Nav2 的入口不是某个函数，是一棵行为树。`bt_navigator` 默认加载 `navigate_to_pose_w_replanning_and_recovery.xml`，这份文件用几十行 XML 写清了“导航到点”到底是件什么事。

骨架是这样的：外面套一个 `RecoveryNode`，允许重试 6 次。里面是一个 `PipelineSequence`，依次选进度检查器、目标检查器、控制器、规划器，然后用 `RateController hz="1.0"` 把规划限到 1 Hz。规划这一段自己还有一层 `RecoveryNode`，失败时清一次全局代价地图再重试。跟随路径那一段同理，失败时清局部代价地图。

最外层兜底的恢复序列是按顺序轮换的：清局部和全局代价地图，原地转 1.57 弧度，等 5 秒，后退 0.3 米，然后重试一轮。这四步看着笨，覆盖面很宽。被临时挡住的通道，清图能救回来；定位飘了，转一圈用激光重新对齐；碰到需要人挪走的东西，等 5 秒常常就等到了。

用行为树而不是状态机的理由很实际。状态机的转移边是平方级增长，加一个恢复动作要改所有状态的出边；行为树把“重试几次”“失败后干什么”做成节点，换一份 XML 就能改策略，调参的人还能用 Groot 把正在跑的树画出来。

一处容易忽略的设计：进度检查器和目标检查器是“什么算失败”的定义。示例里 `required_movement_radius: 0.5`，`movement_time_allowance: 10.0`，意思是十秒内没挪出半米就判定卡住，触发恢复。机器人被线缆绊住慢慢蹭，这条件不成立，它会一直蹭；在窄门口谨慎挪动却可能被误判成卡住。现场那些“莫名其妙原地打转”，多数出在这两个数上。

![行为树结构：主任务序列与恢复分支，重试次数与恢复动作的顺序](images/23-ros2-nav2-moveit/fig-3.png)

*图 3：恢复行为挂在主任务外侧，失败先清图、再转、再等、再退，顺序本身就是一套排查假设。*

## MoveIt 2：一条由适配器串起来的管线

Nav2 处理的是二维平面上的位姿，MoveIt 2 处理的是十几维的关节空间。它的管线不是“调一个规划器”，而是请求进来被一串适配器加工、交给规划插件、再用另一串适配器加工回去。

管线的三个部分写在规划组的配置里。`planning_plugins` 指到 `ompl_interface/OMPLPlanner`，`request_adapters` 依次是 `ResolveConstraintFrames`、`ValidateWorkspaceBounds`、`CheckStartStateBounds`、`CheckStartStateCollision`，前面都带 `default_planning_request_adapters/`；`response_adapters` 是 `AddTimeOptimalParameterization`、`ValidateSolution`、`DisplayMotionPath`，前缀是 `default_planning_response_adapters/`。

请求侧的四个适配器在做同一件事：把不可能成功的请求挡在规划器之外。约束坐标系还没发布的，先解析成具体坐标系；目标点在工作空间外的，直接拒；起点角度超了关节限位的，拒；起点本身就在碰撞里的，拒。这四条挡下来的错误，如果放进去，规划器会花掉整个超时时间然后给你一句没有信息量的“规划失败”。

响应侧的 `AddTimeOptimalParameterization` 是关键一步。规划器输出的是几何路径，一串关节角度，没有时间。这个适配器按关节速度、加速度上限算出每个点的 `time_from_start`，轨迹才变成控制器能执行的东西。想更平滑就换成 Ruckig 的加加速度限制版本，配置文件里留了注释说明怎么加。

规划器本身常用的有 OMPL 里的 `RRTConnect`（快、解不唯一、不保证最优）、`RRTstar`（更优但慢），以及 `TrajOpt` 这类优化型。示例配置把多个 `RRTConnect` 拼进 `AnytimePathShortening`，说明“先出解再说”的场景里它仍是主力。

逆解走 `kdl_kinematics_plugin/KDLKinematicsPlugin`，`kinematics_solver_timeout: 0.05`，单次逆解只给 50 毫秒。目标不可达时这 50 毫秒会反复花掉，表现为“每次规划都慢一拍”。换一个带冗余优化的 IK 插件，常常比调规划器管用。

关节限额在 `joint_limits.yaml`，和 URDF 里的值分开维护：

```yaml
joint_limits:
  panda_joint1:
    has_velocity_limits: true
    max_velocity: 2.1750
    has_acceleration_limits: true
    max_acceleration: 3.75
    has_jerk_limits: true
    max_jerk: 300.0
```

这份文件是时间参数化的输入。速度上限写小了，轨迹被拉长，机械臂慢得像在试探；写大了，控制器跟不上，跟踪误差报警。URDF 里的限位是机械能承受的，这里是本次任务愿意用的，两者不是一回事，混着改最容易出事。

## 控制器：从轨迹到伺服

管线吐出来的轨迹要靠一个 action 送下去。`moveit_simple_controller_manager` 把它转成一个 `FollowJointTrajectory` 目标，发给 ros2_control 的 `joint_trajectory_controller`，控制器在 100 Hz 的循环里按时间戳插值出每个周期的位置指令。

这条链上有四个参数值得记住：

```yaml
trajectory_execution:
  allowed_execution_duration_scaling: 1.2
  allowed_goal_duration_margin: 0.5
  allowed_start_tolerance: 0.01
  execution_duration_monitoring: true
```

`allowed_start_tolerance` 是 0.01 弧度。上一条轨迹结束时的实际位置和本条轨迹的起点差超过这个值，控制器直接拒收，MoveIt 那头只看到执行失败。现场那台机械臂伸出三分之二停住，多半就是这个：上一条轨迹因为碰撞监控提前中止，机械臂停在半路，下一条按理论起点规划，两边对不上。

`allowed_execution_duration_scaling` 和 `allowed_goal_duration_margin` 决定“跑得比计划慢多少算失败”。1.2 倍加 0.5 秒余量比较宽松，负载重、关节要出力的时候不会误报；设得太紧，遇到减速器温升导致的响应变慢就会频繁中止。

需要连续调整的场合（遥操作、视觉伺服、力控贴合）不该走规划管线。MoveIt 2 里对应的是 Servo：`publish_period: 0.01`，也就是 100 Hz 的闭环，`max_expected_latency: 0.1` 表示从发指令到机器人动起来允许 100 毫秒的延迟。奇异点用条件数卡，`lower_singularity_threshold: 10.0` 开始降速，`hard_stop_singularity_threshold: 30.0` 直接停。碰撞检查降到 `collision_check_rate: 10.0`，因为每周期都做全场景检查会把 CPU 吃干净。

这里有一条通用判断：需要跟着外部信号连续变的，用 Servo 这类伺服接口；需要想清楚了再走的，用规划管线。把连续调整硬塞进规划管线，每个周期都要重规划一次，延迟抖动得没法用。

## ros2_control：硬件接口那一层

再往下就是电机了。ros2_control 把这件事抽象成一个硬件接口类，控制器只跟接口打交道，不关心底下是 EtherCAT、CAN 还是仿真。

以 Humble 的头文件为准，一个系统级插件要实现这几个方法：`on_init` 拿硬件信息做初始化，`export_state_interfaces` 和 `export_command_interfaces` 声明自己有哪些状态量和指令量，`read(time, period)` 和 `write(time, period)` 是每个周期被调用一次的那两个函数。多模式切换的场合还要实现 `prepare_command_mode_switch` 和 `perform_command_mode_switch`。

```cpp
// 骨架，签名对齐 hardware_interface::SystemInterface（Humble）
class MyRobot : public hardware_interface::SystemInterface
{
public:
  CallbackReturn on_init(const hardware_interface::HardwareInfo & info) override;
  std::vector<hardware_interface::StateInterface> export_state_interfaces() override;
  std::vector<hardware_interface::CommandInterface> export_command_interfaces() override;
  return_type read(const rclcpp::Time & time, const rclcpp::Duration & period) override;
  return_type write(const rclcpp::Time & time, const rclcpp::Duration & period) override;

private:
  std::vector<double> pos_, vel_, cmd_;   // 预分配，read/write 里不许再分配
};
```

所有控制器共享 `controller_manager` 的同一个循环，`update_rate: 100` 就是每 10 毫秒把 `read`、各控制器的 `update`、`write` 走一遍。这个约束决定了 `read` 和 `write` 里不能干的事：不能 malloc，不能打日志，不能调服务，不能等锁。这些操作的单次耗时都在几十微秒到几毫秒，在 10 毫秒的子周期里就是灾难。

参数在 URDF 的 `<ros2_control>` 标签里声明，`<command_interface name="position"/>` 和 `<state_interface name="velocity"/>` 这样的行决定了控制器能拿到什么。声明了位置指令却想在控制器里做力矩控制，是另一类常见报错，因为接口在硬件层就没开。

## DDS 与 QoS：实时域该牺牲什么

ROS 2 底下是 DDS，QoS 决定一条数据流的性格。默认的发布订阅是可靠、历史深度 10，这是给“每条都不能丢”的数据准备的。

传感器走另一套。`rclcpp::SensorDataQoS()` 是尽力而为、深度 5，对应激光、点云、图像。静态变换用持久性 `transient_local`，新加入的节点也能立刻拿到，不用等下一帧。这两件事在设计上是自洽的：丢失一帧激光无所谓，丢失一个静态外参就要命。

控制回路上的取舍更微妙。关节状态和控制指令高频、量小、只要最新，看起来该用尽力而为加深队列，实际很多团队用的是可靠加深度 1 甚至 5。理由是网络抖动时丢一条位置指令，控制器可能按旧指令多跑一个周期。可靠传输会重传，重传带来的延迟必须以“队列不积压”为前提，深度一大，延迟就随队列长度线性增长。

判断标准一句话：丢一条会不会导致不可恢复，会就用可靠；只关心最新一帧，就用尽力而为加浅队列。中间地带要靠截止时间（deadline）和存活期（liveliness）来兜，让订阅端知道对端多久没动静了。

这一层可以整体换掉。`RMW_IMPLEMENTATION` 选 `rmw_fastrtps_cpp` 还是 `rmw_cyclonedds_cpp`，延迟和 CPU 占用都不一样。同机通信还有零拷贝的路子，Fast DDS 一侧有共享内存传输和数据共享，CycloneDDS 一侧要靠 iceoryx。开不开、省多少跟版本关系很大，自己打时间戳测一遍再定。

排查 QoS 的第一条命令是 `ros2 topic info /scan -v`，两端实际的可靠性、持久性、深度都会打出来。对上一眼能看出问题，对不上再看代码。

## 把感知、规划、控制接成一条真通路

模块跑通以后，真正花时间的是接线。以下五处最常要改。

位姿要从一个地方来。`map` 到 `odom` 由定位发布，`odom` 到 `base_link` 由轮式里程计或视觉惯性发布，机械臂基座再挂到 `base_link` 上。这条链断了，Nav2 说到了，MoveIt 说够不着，两边都不报错。

障碍物要进规划场景。Nav2 的代价地图是二维的，机械臂要躲的是三维的。深度点云要么进 octomap，要么转成 collision object 加进 `planning_scene`。相邻连杆永远“碰撞”这件事要靠允许碰撞矩阵放行，否则每次规划都从“自己在撞自己”开始。

底盘要先停稳再动臂。轮子在转的时候 `odom` 在漂，机械臂按漂移中的基座做规划，抓取点会偏。做法是给底盘速度设一个阈值，连续几个周期低于阈值才触发机械臂任务。

时间轴要统一。仿真时间、硬件时间戳、驱动里补的时间戳，三者混用会让 TF 查不到或者插值出鬼影。`use_sim_time` 只在一个地方设成 true，其余节点跟随。

失败要有出口。Nav2 的恢复行为、MoveIt 的规划失败、控制器拒收轨迹，三条路径都要有上层处理，否则系统会停在一个“看起来在运行”的状态里等人来救。

![完整数据通路：感知经代价地图进入规划，机械臂支路经适配器与轨迹控制器汇合](images/23-ros2-nav2-moveit/fig-4.png)

*图 4：两条支路最终汇合在关节轨迹控制器上，中间每一段都有各自的频率与失败处理。*

## 常见性能坑

分辨率乘以面积是第一个。全局图铺 100 米见方、0.05 米分辨率，四百万个格子，每层遍历一遍，膨胀还要再做一次距离变换。地图大不是问题，大还要高频刷新才是问题。要么降分辨率，要么按区域分图。

碰撞检测是第二个。规划时每段轨迹都要查，octomap 一更新还要重查。允许碰撞矩阵、碰撞 padding、只对运动链做检查，这三招能把耗时压下来一半以上。

局部控制器的算力常被低估。示例里的 MPPI 是 56 个时间步、2000 条采样，20 Hz 下每秒要做两百多万次状态前推。`time_steps` 和 `batch_size` 是直接的旋钮，降一半通常还能跑，只是过窄通道时更保守。

队列深度是隐形的延迟源。深度 10 的可靠订阅，接收端慢一拍就攒下九条过期数据，处理它们的时间全算进延迟。

速度平滑器串在控制器和底盘之间，会引入一阶滤波的相位滞后。急停、避障触发时这段滞后是真实位移，调参时别只盯着平滑效果。

另一个是 CPU 抢占。规划器、点云处理、可视化都跑在普通优先级上，一旦和控制环同核，抖动立刻上去。控制环绑核加实时优先级，比换更快的 CPU 有效得多。

## 收尾

三者的分工可以一句话概括：Nav2 把世界简化成一张能搜的图，MoveIt 2 把目标变成一条带时间的轨迹，实时域保证这些东西都出错时仍然按时把指令发出去。

代价地图决定机器人敢离障碍多近，恢复策略决定它卡住以后怎么自救，适配器决定坏请求能不能被提前挡住，QoS 决定这些信息到对端还剩多少时效。每一处都不难，难的是它们互相牵制，改一个数要在三个地方验证。

这套系统能在人身边跑起来之后，下一个问题不再是性能，而是能不能证明它安全。下一篇[《人机协作的合规底线》](24-iso-safety-standards.md)讲 ISO 10218 与 ISO/TS 15066 要求你拿出什么证据。
