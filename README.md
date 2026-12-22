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

CI 在一次性集群中启动稳定版，通过真实 Service 发送分类请求，切入故意给出错误分类的候选版，以两类业务样本复核质量，失败则切回稳定版并核对响应。重新读取站点清单后，若发现撤权、人工接管或资源变动也会回滚。质量通过只进入复核。切换覆盖整个合成测试服务，未实现生产灰度、连接排空或多机并行。候选即使就绪也可能业务判错。后续将上线前质量检查、流量比例、观测异常冻结与人工接管分别接入总控。

## 设计依据

[天翼云服务部署](https://www.ctyun.cn/document/11060230/11060258)提供运营商业务参考。[Dynamo 架构](https://docs.nvidia.com/dynamo/v1.3.0/getting-started/introduction)用于比较可选路由与规划职责。该仓独立实现，未引入竞品代码和运行依赖。暂不包含 KV 缓存路由、预填充与解码拆分、自适应扩缩容。复用已有端点可避免重复创建实例，真实费用需按客户合同和工作负载测算。
