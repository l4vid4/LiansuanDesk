# 联算台 · LiansuanDesk

**让局域网里的几台电脑，一起跑一个 GGUF 大模型。**

A desktop app for running a single GGUF model across LAN machines with llama.cpp RPC, GPU layer placement and MoE expert offloading.

[![MIT](https://img.shields.io/badge/License-MIT-087f73)](LICENSE)
[![llama.cpp](https://img.shields.io/badge/llama.cpp-b13267-253c50)](https://github.com/ggml-org/llama.cpp/releases/tag/b13267)
[![Windows](https://img.shields.io/badge/Windows-x64-1767ac)](部署指南.md)
[![macOS](https://img.shields.io/badge/Apple_Silicon-experimental-806226)](mac/Mac安装说明.txt)

[快速开始](#快速开始) · [部署指南](部署指南.md) · [使用说明](使用说明.md) · [性能实验](#为什么要选输出层的位置) · [反馈问题](https://github.com/l4vid4/LiansuanDesk/issues)

手里有一台 8 GiB 显存的笔记本，还有一台平时闲着的电脑？把模型放在主机上，让另一台机器分担部分模型层或 MoE 专家。联算台会在启动前估算怎么分，启动后显示各设备实际加载的权重和生成速度。

![联算台集群总览，展示两台设备的可用显存、内存、CPU 线程和网络延迟](docs/overview.png)

## 什么时候值得组网

| 你遇到的情况 | 先试这个设置 | 观察什么 |
| --- | --- | --- |
| 小模型本机就能装下 | 参与设备选「仅本机」跑一次，再试「自动选择」 | 单机速度是比较的基准 |
| 显存放不下，旁边还有一张显卡 | 添加算力节点，输出层选「智能选择」 | 服务接口里的实际权重分布 |
| 大型 MoE 模型启动就内存不足 | 降低上下文，开启专家卸载，允许使用节点 CPU 和内存 | 加载后的工作集、CPU 时间与生成速度 |
| 两台机器都有负载，生成反而慢 | 对比「原分配方式」和「主机显卡优先」 | 相同提示词下的回传量和 token/s |

组网的首要收益是**扩大能运行的模型规模**。两张 8 GiB 显卡各自需要运行空间，层大小、KV 缓存和网络延迟都会影响结果。模型能放进单卡时，单机往往更快。

## 快速开始

Windows 10/11 x64，准备 **64 位 CPython 3.13** 和 pip，预留约 5 GiB 构建空间。首次构建需要联网，模型请自行准备。Windows 支持 CPU 和 NVIDIA CUDA，显卡驱动须兼容 CUDA 13.5。Apple Silicon 构建脚本为实验版本，尚未在 Mac 实机验证。

~~~powershell
git clone https://github.com/l4vid4/LiansuanDesk.git
cd LiansuanDesk
.\start-windows.cmd
~~~

也可以[下载源码 ZIP](https://github.com/l4vid4/LiansuanDesk/archive/refs/heads/main.zip)，解压后双击 **start-windows.cmd**。构建完成后，将整个「应用」目录复制到另一台 Windows 电脑，运行「联算台.exe」。打包安装程序、离线转移和排错见[部署指南](部署指南.md)。

1. **算力节点** 选择内网地址，选择要分享的资源，点击「开启共享」。只把 IP 和四位配对码交给可信主机。以后可一键重连，也可以手动刷新配对码。
2. **调度主机** 打开「集群总览 → 添加节点」，每行输入一组 IP 和配对码，用空格隔开。只需在主机保留 GGUF 文件，节点会收到参与推理所需的权重和中间数据。
3. **模型部署** 选文件或目录，建议从 4096 上下文开始。支持分片 GGUF、自动或手动指定 MoE 卸载层数。检查预计分配后点击「启动模型」。
4. **服务接口** 查看实际分布并测速，复制 API Key 接入客户端。停止时先停主机模型，再关闭节点共享。

![部署页展示示例 MoE 模型的输出层选择、专家卸载和逐设备权重估算](docs/deploy.png)

> 两张截图由桌面程序渲染，使用示例设备、地址和模型元数据。部署页数值是规划器的估算，性能实验另列于下文。

## 调用 API

默认端口为 `11434`，模型别名为 `liansuan`。OpenAI 兼容客户端的 Base URL 填 `http://127.0.0.1:11434/v1`。Ollama 兼容客户端使用 `http://127.0.0.1:11434`，需要支持自定义认证头。远程访问请换成主机内网 IP。

每次打开应用默认生成新的随机密钥。需要固定密钥时，在启动调度主机前设置环境变量 `LIANSUAN_API_KEY`。下面的 Python 示例只用标准库，运行后按提示粘贴从「服务接口」复制的密钥。

~~~python
import getpass
import json
from urllib.request import Request, urlopen

key = getpass.getpass("API Key: ")
body = {"model": "liansuan", "stream": False,
        "messages": [{"role": "user", "content": "用一句话介绍 MoE。"}]}
req = Request("http://127.0.0.1:11434/v1/chat/completions",
              data=json.dumps(body).encode(),
              headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
with urlopen(req, timeout=180) as response:
    print(json.load(response)["choices"][0]["message"]["content"])
~~~

支持文本对话和流式生成，一次加载一个主模型。Ollama 兼容层提供 `/api/chat`、`/api/generate` 等常用路由，未实现模型下载、嵌入或工具调用。详见[接口清单与 PowerShell 示例](使用说明.md)。

> **仅限可信隔离内网。** 模型启动后，HTTP API 默认监听所有 IPv4 网卡，密钥和请求内容未经 HTTP 层加密。请限制防火墙入站来源，避免公网转发。节点使用 TCP 51681 配对和传输，原始 ggml RPC 仅监听本机回环。短配对码和 TLS 隧道无法消除[实验性 RPC 的风险](https://github.com/ggml-org/llama.cpp/blob/master/tools/rpc/README.md)，仅连接自己信任的设备。

## 为什么要选输出层的位置

输出层在远端时，主机可能每生成一步都要收回整个词表的分数。让主机做最后一次投影，网络上传的就可能只剩一条隐藏状态向量。联算台会给输出层预留显存，再调整其他层的位置。容量不足时可回退。

**双机观察** · 千兆局域网，Qwen3.5-9B-Q4_K_M，4096 上下文。原分配下约 21.45–21.94 token/s，每步回传约 1 MB。尚无同一双机环境下调整后的对照结果。

**单机回环实验** · 同一张 RTX 5060 Laptop GPU（8 GiB）上运行主机和 RPC 进程，llama.cpp b13267，模型和上下文同上。温度 0，关闭思考，要求从 1 数到 100，截取 40 个生成 token。回传量取流式内容增量之间接收字节数的中位数。

| 分配策略 | 主机侧权重 | RPC 侧权重 | 每步回传 | 生成速度 |
| --- | ---: | ---: | ---: | ---: |
| 原分配方式 | 2157.75 MiB | 2703.53 MiB | 993,288 B | 45.51 token/s |
| 主机显卡优先 | 2444.31 MiB | 2416.97 MiB | 16,392 B | 54.06 token/s |
| 智能选择，直接单卡 | 全部 | 无 | 0 B | 63.83 token/s |

这次回环实验中，主机侧多放了约 287 MiB 权重，每步回传减少约 98.35%。该比例描述的是**回传字节数**。真实双机速度还受网络、显卡和模型架构影响。可以从 [分配算法](src/models.py)、[调度逻辑](src/core.py) 和 [策略测试](tests/output_plan.py) 看实现。

## 参与项目

如果联算台帮你跑起了原本装不下的模型，欢迎点个 **Star**。更想听到你的实测结果，尤其是不同显卡搭配、2.5G 网络和 Apple Silicon。提交 [Issue](https://github.com/l4vid4/LiansuanDesk/issues) 时请附模型与量化、上下文、各设备分到的 MiB、网络类型和 token/s。请先遮住密钥、配对码、IP 和个人路径。

联算台原创代码采用 [MIT](LICENSE) 许可，允许修改、分发和商用，请保留版权和许可声明。感谢 [llama.cpp](https://github.com/ggml-org/llama.cpp) 及 Qt for Python。第三方组件和模型遵循各自许可，见 [licenses](licenses/)。
