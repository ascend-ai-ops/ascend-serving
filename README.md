# Ascend Serving

[Ascend AI Ops 总控](https://github.com/ascend-ai-ops/ascend-ai-ops) · [部署与回滚验证](https://github.com/ascend-ai-ops/ascend-serving/actions/workflows/verify.yml)

按运营商已有资源选择接入模式。站点清单由受信的运管系统提供，业务申请只能引用授权模型和租户。输出供独立审核，命令行不连接集群。

| 场景 | 交付 | 当前边界 |
| --- | --- | --- |
| 客户已有模型 API | 复用批准的 HTTPS 端点和凭据引用，不分配新实例 | 仅编译路由意图，不读凭据、不发外部请求 |
| 专属推理资源池 | Kubernetes Deployment 和 ClusterIP Service，按副本与张量并行度检查余量 | vLLM-Ascend、SGLang 为待上机核对的命令模板，需现场镜像摘要、设备插件、节点标签和模型 PVC |
| 低成本初验 | 临时单节点 kind，CPU 文本分类器和两版服务选择器 | 只测部署、访问和回滚，不代表大模型或昇腾性能 |

## 本地编译

```sh
python3 -B serving.py site.json adopt.json
python3 -B serving.py site.json deploy.json
python3 -B -m unittest -v
```

示例域名不可用。示例部署使用 CI 本地镜像。free 表示扣除已运行服务后的可用设备数，reserve 是继续保留的数量。资源频繁变化时暂缓新增部署。集群实际调度仍可能受节点碎片影响，静态核算不授予租约。

## 发布演练

稳定 Service 的选择器保持不变。CI 在临时 kind 集群中另建候选 Service，先发报修和账单两类私有探测。预检失败时不给候选分配测试业务。预检成功后，串行测试客户端每十个请求最多选一个，每窗最多三个，受保护请求走稳定版。客户端逐次读取 ConfigMap 策略。发生人工接管、授权变化、质量错误或结果不确定时，停止向候选发送新请求。窗口和未确认状态保存在本地 SQLite 中。

三组各 30 条合成请求。第一组模拟服务已就绪但业务预检失败。第二组在第 20 条暴露预检未覆盖的错误。第三组在第 20 条前切到人工模式。通过 `python3 -B canary_review.py canary.json 采集提交号` 复核 CI 归档。耗时包含 kubectl 调用，不能视为推理性能。

该实验是客户端按序号分流。ConfigMap 读取与 HTTP 调用之间仍存在时间窗口，未验证网关强制隔离、分布式限额、并发撤权或生产审批。任何结果都不自动发布。

## 设计依据

[天翼云服务部署](https://www.ctyun.cn/document/11060230/11060258)提供运营商业务参考。[Dynamo 架构](https://docs.nvidia.com/dynamo/v1.3.0/getting-started/introduction)用于比较可选路由与规划职责。该仓独立实现，未引入竞品代码和运行依赖。暂不包含 KV 缓存路由、预填充与解码拆分、自适应扩缩容。复用已有端点可避免重复创建实例，真实费用需按客户合同和工作负载测算。

## 入口接管与写入故障

隔离集群中两个 HTTP 入口共用一个写入服务。首次授权由试验控制器显式下达。写入 Pod 使用单节点 PVC 保存 SQLite，重启一律暂停原有自动窗口，保留人工接管状态。数据库为空时拒绝请求，禁止启动时自动创建授权。

CI 在候选分类器收到第十笔请求后暂停其响应，替换写入 Pod，通过另一入口重试。检查原始收件记录、503、请求冲突、旧版本授权和后续稳定版路由。收到请求不能证明业务执行成功，未确认的预留保持未知。尚未覆盖跨节点容灾、多写者竞争、可信身份、未知结果的人工核销或生产流量。
