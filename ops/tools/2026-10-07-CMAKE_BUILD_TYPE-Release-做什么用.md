---
title: CMAKE_BUILD_TYPE=Release 做什么用：优化等级、NDEBUG 陷阱与三种传参方式
date: 2026-10-07
category: ops/tools
tags: [CMake, 编译, 构建, 优化]
status: resolved
---

## 问题

构建说明里常见这样一行：

```bash
# CMAKE_BUILD_TYPE=Release 保证更好的性能
make CMAKE_BUILD_TYPE=Release
```

`CMAKE_BUILD_TYPE` 是什么？为什么设成 `Release` 就能"性能更好"？这个 `make xxx=yyy` 的写法可靠吗？

## 结论

`CMAKE_BUILD_TYPE` 是 **CMake 的构建类型选择器**：它本身不含任何优化逻辑，只是一个名字，CMake 拿这个名字去查一张表，取出对应的一组编译器 flag 塞进编译命令。

- `Release` → `-O3 -DNDEBUG`；`Debug` → `-g`；`RelWithDebInfo` → `-O2 -g -DNDEBUG`；`MinSizeRel` → `-Os -DNDEBUG`。
- 所以"更好的性能"来源就两条：**`-O3`**（开优化）和 **`-DNDEBUG`**（把 `assert` 整个删掉）。不设这个变量时，很多项目会**一个优化 flag 都不加**，等价于 `-O0`。
- ⚠️ **`-DNDEBUG` 是语义变更，不只是提速**：`assert(x)` 里的 `x` 在 Release 下**根本不会被求值**。`assert(++i > 0)` 这种写法在 Release 下 `i` 不会自增。
- ⚠️ **`make CMAKE_BUILD_TYPE=Release` 只在特定条件下生效，失效时完全静默**——不报错、不警告，你拿到一个没优化的二进制还以为优化过了。细节见第五节。
- 单配置生成器（Unix Makefiles / Ninja）用 `-DCMAKE_BUILD_TYPE=Release`；多配置生成器（Visual Studio / Xcode / Ninja Multi-Config）**该变量被忽略**，要用 `cmake --build . --config Release`。

一句话记法：**`CMAKE_BUILD_TYPE` 是给单配置生成器选 flag 组合的开关，传参要走 `cmake -D`，而且 `Release` 会顺手删掉你的 `assert`。**

## 详细分析

### 一、CMAKE_BUILD_TYPE 是什么：一个「命名 flag 集合」的选择器

CMake 本身不编译代码，它生成 Makefile / ninja 文件，再由 make / ninja 调 gcc。中间这一步里，CMake 需要决定"给编译器传什么 flag"——调试构建要 `-g`，发布构建要 `-O3`。`CMAKE_BUILD_TYPE` 就是这个决定的载体。

它的工作方式是一张**查表**：

```
CMAKE_BUILD_TYPE = "Release"
        ↓  CMake 拼出变量名
CMAKE_CXX_FLAGS_RELEASE
        ↓  取值（内置默认）
"-O3 -DNDEBUG"
        ↓  追加到
g++ ... -O3 -DNDEBUG -o demo demo.cpp
```

几个由此推出的性质：

- **值是什么不重要，重要的是表里有没有对应项。** 写成 `release`（小写）、`Production`、`FastBuild` 这类非标准值时，CMake 会去找 `CMAKE_CXX_FLAGS_RELEASE` / `CMAKE_CXX_FLAGS_PRODUCTION` / `CMAKE_CXX_FLAGS_FASTBUILD` 这些变量——内置的只有那四个标准类型，自定义类型必须由项目自己定义 flag 变量，否则**该类型等于没有 flag**。
- **它只是一个 cache 变量（缓存变量）**，值存在 `CMakeCache.txt` 里，配置阶段确定，之后每次构建都从缓存读。这就是第五节那个坑的根源。
- **修改默认 flag 有正规入口**：在 `CMakeLists.txt` 里 `set(CMAKE_CXX_FLAGS_RELEASE "-O2 -DNDEBUG")`，而不是在命令行硬拼 `CXXFLAGS`。

### 二、四种标准构建类型各自加了什么 flag（实测）

下面这张表的 flag 一列来自 CMake 自己的编译器模块源码（`Modules/Compiler/GNU.cmake`），不是记忆：

```cmake
string(APPEND CMAKE_${lang}_FLAGS_MINSIZEREL_INIT " -Os")
string(APPEND CMAKE_${lang}_FLAGS_RELEASE_INIT " -O3")
string(APPEND CMAKE_${lang}_FLAGS_RELWITHDEBINFO_INIT " -O2 -g")
  ...
  string(APPEND CMAKE_${lang}_FLAGS_MINSIZEREL_INIT " -DNDEBUG")
  string(APPEND CMAKE_${lang}_FLAGS_RELEASE_INIT " -DNDEBUG")
  string(APPEND CMAKE_${lang}_FLAGS_RELWITHDEBINFO_INIT " -DNDEBUG")
```

| `CMAKE_BUILD_TYPE` | 实际 flag | 优化 | 调试符号 | `assert` | 典型用途 |
| --- | --- | --- | --- | --- | --- |
| **不设置** | *（无）* | 无（等价 `-O0`） | 无 | ✅ 生效 | 谁都不想要，但很多项目默认就是它 |
| `Debug` | `-g` | 无（等价 `-O0`） | ✅ 有 | ✅ 生效 | 断点调试、gdb |
| `Release` | `-O3 -DNDEBUG` | `-O3` | ❌ 无 | ❌ 被删除 | 生产发布、跑性能测试 |
| `RelWithDebInfo` | `-O2 -g -DNDEBUG` | `-O2` | ✅ 有 | ❌ 被删除 | 要性能又要能看栈回溯/采样剖析 |
| `MinSizeRel` | `-Os -DNDEBUG` | `-Os`（优化体积） | ❌ 无 | ❌ 被删除 | 嵌入式、体积敏感的产物 |

几个容易看漏的点：

- **`Debug` 没有显式 `-O0`**，只是"不加 `-O` 参数"，于是落到编译器的默认值 `-O0`。效果一样。
- **"不设置"和 `Debug` 几乎等价**（实测 251ms vs 243ms），但前者连调试符号都没有——是最糟的组合，却常因为没人管而是默认状态。
- **只有 `Release`/`RelWithDebInfo`/`MinSizeRel` 带 `-DNDEBUG`，"不设置"和 `Debug` 都不带**。这是第四节的引子。

### 三、-DNDEBUG 不只是提速，它会改变程序语义

`assert` 是**宏**，不是函数。它的定义大致等价于：

```c
#ifdef NDEBUG
  #define assert(expr)  ((void)0)
#else
  #define assert(expr)  ((expr) ? (void)0 : abort_with_message(#expr, __FILE__, __LINE__))
#endif
```

关键在 `((void)0)`——**`expr` 这个表达式整个被替换掉了，不是"求值后不检查"**。用下面这段代码验证：

```c
static int side_effect_counter = 0;
for (int i = 0; i < 5; ++i)
    assert(++side_effect_counter > 0);
```

实测结果：

| 构建类型 | `NDEBUG` | `side_effect_counter` |
| --- | --- | --- |
| 不设置 / `Debug` | off | **5** |
| `Release` / `RelWithDebInfo` / `MinSizeRel` | on | **0** |

同一次循环，同一个变量，Release 下停在 0。这意味着：

- `assert(ptr = malloc(n))`、`assert(++i)`、`assert(close(fd) == 0)` 这类**把副作用写进 assert 的代码，在 Release 下行为完全不同**。这是 C/C++ 里公认的反模式，正确写法是 `p = malloc(n); assert(p);`。
- 更隐蔽的是**标准库也会读 `NDEBUG`**。比如 libstdc++ 的部分边界检查、部分第三方库的"调试期自检"（自检本身可能有副作用或耗时），都会随 `NDEBUG` 一起开关。
- 所以 `Release` 跑出来的**不只是"更快"，而是"另一个程序"**。用它跑性能测试时，如果 `assert` 里恰好包着被计入耗时的工作，测出来的数字不能代表 Debug 版本；反过来，Release 下的崩溃点也可能和 Debug 下不在同一处（因为 assert 该拦住的地方没拦）。

要让 `assert` 在优化构建里保留，用 `RelWithDebInfo` **不解决问题**（它同样带 `-DNDEBUG`）。正确做法是在项目里显式 `-UNDEBUG`，或者把检查改成不依赖 `assert` 的显式 `if`。

### 四、单配置 vs 多配置生成器：同一个变量，两种命运

CMake 的生成器分两类，`CMAKE_BUILD_TYPE` 只对第一类有意义。

| | 单配置生成器 | 多配置生成器 |
| --- | --- | --- |
| 例子 | Unix Makefiles、Ninja | Visual Studio、Xcode、**Ninja Multi-Config** |
| 构建类型何时定 | **配置时**（`cmake -D...`），写进 cache | **构建时**（`cmake --build . --config Release`） |
| `CMAKE_BUILD_TYPE` | 有效 | **被忽略** |
| 一次配置能出几种类型 | 一种 | 多种，各自一个子目录 |
| 切换类型 | 重新配置 | 换 `--config` 参数 |

给多配置生成器传 `-DCMAKE_BUILD_TYPE=Release` 时，CMake 会**明确警告**（这点比单配置的静默失效友好）：

```
CMake Warning:
  Manually-specified variables were not used by the project:

    CMAKE_BUILD_TYPE
```

同时 `CMakeCache.txt` 里那条记录的**类型是 `UNINITIALIZED`**（`CMAKE_BUILD_TYPE:UNINITIALIZED=Release`），而不是正常的 `STRING`——因为没有任何代码声明过它，它只是命令行透传进来的一条死记录。

多配置生成器的好处是**同一构建目录下并存**，实测一次构建就得到两个产物：

```bash
cmake -S . -B build -G "Ninja Multi-Config"
cmake --build build --config Debug
cmake --build build --config Release
# build/Debug/demo  build/Release/demo
# Debug    matmul=246.6ms  side_effect_counter=5  NDEBUG=off
# Release  matmul=21.3ms   side_effect_counter=0  NDEBUG=on
```

判断手上是哪种生成器：看 `CMakeCache.txt` 里的 `CMAKE_GENERATOR`，或 `CMakeFiles/` 下有没有按类型分的子目录。**不确定时的通用写法**是 `cmake --build . --config Release`——单配置生成器会忽略 `--config`，多配置生成器才用它，两边都能跑。

### 五、`make CMAKE_BUILD_TYPE=Release` 什么时候生效、什么时候静默失效

这是最值得记的一节，因为它解释了为什么**同一条命令有时候管用、有时候不管用**。

先理清 `make VAR=value` 到底做了什么：

1. make 把 `VAR=value` 当成**命令行变量**，优先级高于 Makefile 里的同名赋值；
2. make 会把这个命令行变量**导出到每条 recipe 的环境变量里**——实测可以看见它确实到了：

```bash
$ printf 'probe:\n\t@echo "recipe 里看到 CMAKE_BUILD_TYPE=[$$CMAKE_BUILD_TYPE]"\n' > probe.mk
$ make -f probe.mk CMAKE_BUILD_TYPE=Release
recipe 里看到 CMAKE_BUILD_TYPE=[Release]      # ← 变量确实送到了
```

所以变量**送到了**。问题在于 CMake 会不会读它。而 CMake 官方文档对 `CMAKE_BUILD_TYPE` 的说明里有关键一句：

> This variable is initialized by the first `project()` or `enable_language()` command called in a project **when a new build tree is first created**. **If the `CMAKE_BUILD_TYPE` environment variable is set, its value is used.**

也就是：**CMake 读的是环境变量，但只在「首次创建构建树」那一刻读**。之后值就冻进 `CMakeCache.txt` 了。

由此得到完整规则：

| 场景 | `make CMAKE_BUILD_TYPE=Release` 的结果 |
| --- | --- |
| **构建目录尚不存在**（首次配置） | ✅ **生效**。env 变量被 CMake 采纳，cache 写成 `Release` |
| **构建目录已存在**（`CMakeCache.txt` 在位），且 Makefile 没转发 `-D` | ❌ **静默失效**。cache 保持原值，**不报错、不警告** |
| **构建目录已存在**，但项目 Makefile 显式转发了 `-DCMAKE_BUILD_TYPE=$(CMAKE_BUILD_TYPE)` | ✅ **生效**。项目文档里能这么写，靠的就是这一行转发 |

实测三种场景：

```bash
# 场景 A：目录不存在 —— 生效
$ rm -rf envtest && make CMAKE_BUILD_TYPE=Release   # Makefile 里只有裸 cmake，没有 -D
result=1200.0  matmul=22.6ms  side_effect_counter=0  NDEBUG=on
$ grep ^CMAKE_BUILD_TYPE envtest/CMakeCache.txt
CMAKE_BUILD_TYPE:STRING=Release                    # ← 采纳了

# 场景 B：目录已存在 —— 静默失效
$ make CMAKE_BUILD_TYPE=Debug                       # 想改成 Debug
result=1200.0  matmul=20.3ms  side_effect_counter=0  NDEBUG=on   # ← 还是 Release！
$ grep ^CMAKE_BUILD_TYPE envtest/CMakeCache.txt
CMAKE_BUILD_TYPE:STRING=Release                    # ← 纹丝不动，且无任何警告
```

场景 B 里 `make` 甚至**重新链接了一遍**（输出里有 `Linking CXX executable demo`），看起来"干活了"，实际 flag 一个没变。**这种"看起来成功了"的失败最难发现。**

场景 C 是项目自己转发，看了就明白为什么它在别的项目上能用：

```make
# 项目顶层 Makefile 里的转发写法
CMAKE_BUILD_TYPE ?= RelWithDebInfo          # ← ?= 只在不传参时给默认值

all:
	cmake -S . -B build -DCMAKE_BUILD_TYPE=$(CMAKE_BUILD_TYPE)
	cmake --build build
```

实测：默认走 `RelWithDebInfo`（`-O2 -g -DNDEBUG`，43.5ms）；`make CMAKE_BUILD_TYPE=Release` 走 `Release`（`-O3`，21.0ms）。**能生效纯粹是因为 Makefile 里写了 `-D` 转发**，不是因为 `make VAR=value` 这个形式本身对 CMake 有魔力。

**结论：看到 `make CMAKE_BUILD_TYPE=Release` 时，先去项目顶层 Makefile 里 grep 一下 `CMAKE_BUILD_TYPE`。**

- 有 `-DCMAKE_BUILD_TYPE=$(CMAKE_BUILD_TYPE)` 之类的转发 → 写法有效，照抄无妨。
- 没有转发 → 这条命令**只是个空动作**。改成 `cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build`。

### 六、"保证更好的性能"这个说法要打折扣

`-O3` 确实能让计算密集代码快很多——实测朴素矩阵乘法从 251ms 掉到 24ms，约 **10 倍**。但这句注释里的"保证"至少有三处站不住：

1. **`-O3` 不保证比 `-O2` 快。** `-O3` 相对 `-O2` 主要多了激进向量化、循环展开、更狠的内联。对循环体大、分支多的代码，这些变换会撑爆指令缓存（i-cache），反而变慢。实测数据就有暗示：`-O3` 24.2ms / `-O2` 36.3ms 是这个矩阵乘法下的结果，**换一段代码排序可能反过来**。要定优化等级，唯一可靠办法是实测。
2. **`Release` 不含 LTO 和 PGO。** 跨编译单元的优化（LTO）要另外开 `CMAKE_INTERPROCEDURAL_OPTIMIZATION`，基于真实运行剖面的优化（PGO）要两阶段构建。大型项目这几项的影响常超过 `-O2`→`-O3`。
3. **可能压根没生效。** 就是第五节的坑——构建目录已存在时这条命令是空动作，你测出来的"性能"其实是不优化版本。**在拿它做性能结论之前，必须先验证 flag 真的进去了**（下一节）。

反过来，`Release` 的代价也要认：**没有调试符号**，线上崩溃拿到的栈回溯只有地址没有函数名和行号。要兼顾，用 `RelWithDebInfo`（`-O2 -g -DNDEBUG`）——实测比 `Release` 慢约 50%（36.3ms vs 24.2ms），换来可读的栈，通常值得。

### 七、怎么确认构建类型真的生效了（验证方案）

四条按可靠性递增，**任何性能结论之前至少做第一条**：

```bash
# 1. 直接看 cache 里存的值 —— 最快
grep '^CMAKE_BUILD_TYPE' build/CMakeCache.txt
# CMAKE_BUILD_TYPE:STRING=Release
# 若显示 UNINITIALIZED 或缺这一行，说明没生效

# 2. 让构建过程把真实命令行打出来 —— 看 flag 是否真的出现
cmake --build build --verbose          # 或 make -C build VERBOSE=1
# 输出里应看到 -O3 -DNDEBUG

# 3. 导出编译数据库，逐文件核对 —— 最准，适合排查"某些文件没吃到 flag"
cmake -S . -B build -DCMAKE_EXPORT_COMPILE_COMMANDS=ON
python3 -c "
import json
cc = json.load(open('build/compile_commands.json'))
print(' '.join(t for t in cc[0]['command'].split() if t.startswith('-O') or t == '-DNDEBUG'))"

# 4. 从产物本身反推 —— 不依赖构建系统自述
#    有调试符号：file / readelf
file build/demo     # Release 下应显示 "stripped" 或至少不含 "with debug_info"
#    或者直接在程序里观察 NDEBUG 的效果（见第三节那个 assert 测法）
```

还有一条**结构性**建议，比任何检查都省事：**不同构建类型用不同构建目录**。

```bash
cmake -S . -B build-release -DCMAKE_BUILD_TYPE=Release
cmake -S . -B build-debug   -DCMAKE_BUILD_TYPE=Debug
```

理由有二：一是避免第五节的缓存陷阱（每个目录的 cache 各自独立）；二是在同一个目录里改构建类型，**上一次的 `.o` 文件残留**容易造成"新旧 flag 混合"的鬼问题，排查成本远高于多占几百 MB 磁盘。多配置生成器（第四节）在单个目录下自动做了这件事。

## 实测记录

环境：cmake 3.31.6、gcc 14.2.0（Debian 13）。被测程序为 320×320 `double` 朴素矩阵乘法（约 3270 万次乘加），外加一个把 `++` 写在 `assert` 里的计数器。

各构建类型的 flag（取自 `compile_commands.json`）与运行结果：

| `CMAKE_BUILD_TYPE` | flag | `matmul` | `side_effect_counter` | `NDEBUG` |
| --- | --- | --- | --- | --- |
| 不设置 | *（无）* | 251.4 ms | 5 | off |
| `Debug` | `-g` | 243.4 ms | 5 | off |
| `Release` | `-O3 -DNDEBUG` | 24.2 ms | **0** | on |
| `RelWithDebInfo` | `-O2 -g -DNDEBUG` | 36.3 ms | **0** | on |
| `MinSizeRel` | `-Os -DNDEBUG` | 24.8 ms | **0** | on |

同一配置重复运行有 10–15% 波动（`Release` 三次分别测得 24.2 / 21.3 / 22.6 ms），上表取首次结果，**倍数关系（约 10 倍）比绝对值可靠**。

`make VAR=value` 的变量传递与生效边界：

| 测试 | 结果 |
| --- | --- |
| `make CMAKE_BUILD_TYPE=Release`，构建目录**不存在** | cache 写入 `STRING=Release`，`-O3` 生效 |
| `make CMAKE_BUILD_TYPE=Debug`，构建目录**已存在**（原为 Release） | cache 仍为 `Release`，二进制未变，**无任何警告** |
| `make CMAKE_BUILD_TYPE=Release`，Makefile 显式 `-D` 转发 | 生效（21.0 ms，`-O3`） |
| `make -f probe.mk CMAKE_BUILD_TYPE=Release`（只打印） | recipe 环境里可读到 `Release` |
| `cmake -G "Ninja Multi-Config" -DCMAKE_BUILD_TYPE=Release` | 警告 `Manually-specified variables were not used by the project`，cache 类型为 `UNINITIALIZED` |
| `cmake --build . --config {Debug,Release}`（Ninja Multi-Config） | 并存 `Debug/demo`（246.6 ms）与 `Release/demo`（21.3 ms） |

CMake 内置默认 flag 的出处（`/usr/share/cmake-3.31/Modules/Compiler/GNU.cmake` 第 58–64 行）已核对，与实测 flag 一致。

## 参考资料

- [CMAKE_BUILD_TYPE 变量文档](https://cmake.org/cmake/help/latest/variable/CMAKE_BUILD_TYPE.html) —— "If the `CMAKE_BUILD_TYPE` environment variable is set, its value is used"，且仅限首次创建构建树时
- [Build Configurations](https://cmake.org/cmake/help/latest/manual/cmake-buildsystem.7.html#build-configurations) —— 单配置与多配置生成器的区别、自定义构建类型的定义方式
- [CMAKE_CONFIGURATION_TYPES](https://cmake.org/cmake/help/latest/variable/CMAKE_CONFIGURATION_TYPES.html) —— 多配置生成器下控制可用构建类型
- [assert(3) man page](https://man7.org/linux/man-pages/man3/assert.3.html) —— "if `NDEBUG` is defined ... the expression is not evaluated"
- [CMake 源码 `Modules/Compiler/GNU.cmake`](https://gitlab.kitware.com/cmake/cmake/-/blob/master/Modules/Compiler/GNU.cmake) —— 各构建类型默认 flag 的权威出处
