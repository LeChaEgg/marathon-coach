# Hevy 配置提示词（给 computer-use 代理，通过 iPhone 镜像操作）

用途：把 `plan/strength.md` 的三个模版完整配置进手机上的 Hevy，包括自定义动作、三套训练模版、组数/时长/休息时间、备注，以及写入 Apple 健康的同步设置。
下面「提示词」一节整段复制给代理即可。动作和数值与 `plan/strength.md` 一致；那份文件改了以后，这里也要同步改。

---

## 提示词

你是我的手机操作助手。通过 Mac 上的「iPhone 镜像」(iPhone Mirroring) 操作我的 iPhone，在 Hevy 里配置一套马拉松备赛力量训练，并打开同步到 Apple 健康的设置。按下面的步骤逐项完成，每一步做完都截图确认后再继续。

### 0. 规则（必须遵守）

1. **不付费**：不点任何订阅、购买、试用、升级 Hevy Pro 的按钮。遇到付费墙（例如自定义动作或模版数量超出免费额度），立刻停下，告诉我卡在哪一步、提示原文是什么。
2. **不删除、不改动已有内容**：不删除、不修改 Hevy 里已有的模版、动作和历史训练。名字冲突时，新建的加后缀「 (2027)」，不覆盖原有的。
3. **不改账号**：不登录或退出账号，不改邮箱、密码、隐私和社交设置，不关注任何人，不发帖。
4. **健康权限只改 Hevy 自己的**：只给 Hevy 打开「写入体能训练」等权限，不动其他 App 的健康权限，也不删除健康数据。
5. **不开始训练**：不点「开始训练」(Start Workout)，因为一旦开始就会生成一条训练记录。只创建和保存模版。
6. 界面和我描述的不一样时（Hevy 改版、按钮名称不同），先找功能相同的入口；找不到就停下来问我，不要猜着点。
7. 单位用公制：kg、km。
8. 所有文字照抄下面的内容，包括中文备注和英文名称。

### 1. 基础设置

1. 打开 Hevy → 个人页 (Profile) → 右上角设置 (Settings)。
2. 单位 (Units)：重量 kg、距离 km、身体尺寸 cm。
3. 找到 Apple 健康的设置：Settings → Integrations (或 Apple Health / Health)，打开连接，系统弹出健康权限页时：
   - **允许写入 (Allow "Hevy" to Write)**：体能训练 (Workouts)、动态能量 (Active Energy)，有的话都打开。
   - 读取权限：身体质量、心率可以打开，其他保持默认。
4. 默认休息计时器 (Default Rest Timer)：如果有全局设置，设为 90 秒；后面每个动作还会单独设置。
5. 截图：单位设置页、健康集成页。

### 2. 动作：先搜索，没有再自定义

在新建模版添加动作时，先在动作库里搜英文名。**能找到就用库里的，找不到才新建自定义动作**（Add Exercise → 右上角 Create / Custom Exercise），尽量少建自定义动作，以免超出免费额度。

| 代号 | 先搜这个名字 | 找不到时新建：名称 | 器械 Equipment | 主要肌群 Primary | 记录类型 Exercise Type |
|---|---|---|---|---|---|
| A1 | Bulgarian Split Squat (Dumbbell) | — | Dumbbell | Quadriceps | Weight & Reps |
| A2 | Single Leg Romanian Deadlift (Dumbbell) | — | Dumbbell | Hamstrings | Weight & Reps |
| A3 | Seated Calf Raise | Seated Calf Raise (DB on knee) | Dumbbell | Calves | Weight & Reps |
| A4 | Single Leg Standing Calf Raise | Single Leg Calf Raise (Step) | Dumbbell | Calves | Weight & Reps |
| A5 / B5 | Tibialis Raise | Tibialis Raise | None / Other | Shins（无此项选 Calves 或 Other） | Bodyweight Reps |
| B1 | Pogo Hops（也可能叫 Pogo Jumps / Jump Rope） | Pogo Hops | None | Calves | Duration |
| B2 | Bent-Knee Single Leg Calf Hold / Isometric Calf Raise Hold | Bent-Knee SL Calf Hold | None | Calves | Duration |
| B3 | Single Leg Glute Bridge | — | None | Glutes | Bodyweight Reps |
| B4 | Lateral Band Walk（没有就用 Clamshell） | — | Resistance Band | Abductors（或 Glutes） | Bodyweight Reps |
| C1 | Dead Bug | — | None | Abdominals | Bodyweight Reps |
| C2 | Copenhagen Plank（没有就先用 Side Plank） | Copenhagen Plank | None | Adductors | Duration |
| C3 | Pallof Press | — | Cable（没有缆绳就选 Resistance Band） | Abdominals | Weight & Reps |
| C4 | Bird Dog | — | None | Lower Back（或 Abdominals） | Bodyweight Reps |

- 库里的名字和表里略有不同、但明显是同一个动作（例如 "Calf Raise (Seated)"），直接用库里的。
- 同一动作库里有多个器械版本时，选表里写的器械。
- 截图：每个新建的自定义动作保存后的详情页。

### 3. 建文件夹

Routines（训练/模版页）→ 新建文件夹 (New Folder)，命名 `Marathon 2027`。下面三个模版都放在这个文件夹里。Hevy 没有文件夹功能时跳过这一步。

### 4. 模版 A：`Marathon - Legs Heavy`

新建模版 (New Routine)。名称必须完全一致：`Marathon - Legs Heavy`。

模版备注 (Routine Notes)，原样填写：
```
周四，先跑恢复跑再练（不要先练腿再跑）。30–35 分钟。每组留 2–3 次余力（RIR 2–3），不练到力竭。
W50–W51：A1、A2 只做前 2 组，自重或轻哑铃。W03 起负重不再加。W07 是最后一次 A（2 组、约 70% 负重）。W08–W09 不做。
时间不够只做 A3+A4+A5（10 分钟）。
疼痛规则：胫骨点状压痛/单脚跳痛 ≥2/10 → 不做 A1；右大腿前侧酸 ≥2/10 → 不做 A1。
```

| 顺序 | 动作 | 组数 | 每组目标 | 休息 | 动作备注（填到该动作的 Notes） |
|---|---|---|---|---|---|
| 1 | A1 Bulgarian Split Squat | 3 | 8 次（每侧） | 1 分 30 秒 | 每侧 6–8 次；下蹲 2 秒控速、起身果断。W50–W51 只做前 2 组。 |
| 2 | A2 Single Leg Romanian Deadlift | 3 | 8 次（每侧） | 1 分 30 秒 | 每侧 8 次；髋部发力、背平。W50–W51 只做前 2 组。 |
| 3 | A3 Seated Calf Raise | 3 | 12 次 | 1 分 15 秒 | 10–12 次；顶峰停 1 秒、下放 3 秒，负重要足。防胫骨最重要的一项。 |
| 4 | A4 Single Leg Standing Calf Raise | 3 | 12 次（每侧） | 1 分钟 | 每侧 10–12 次；站台阶边缘全幅度，可手持哑铃。 |
| 5 | A5 Tibialis Raise | 3 | 20 次 | 45 秒 | 15–20 次；靠墙或负重。 |

- 每组的重量先留空（我自己练的时候填）。Hevy 要求填数字时，次数填上表的数字，重量填 0。
- 「每侧」的动作：每组次数填一侧的数，备注写「每侧」。不要把组数翻倍。
- 每个动作的休息计时器 (Rest Timer) 按上表设置。

### 5. 模版 B：`Marathon - Calf & Activation`

名称必须完全一致：`Marathon - Calf & Activation`。

模版备注：
```
周二，20 分钟。只练刚度和激活，不制造酸痛：任何一项练出“酸”就停。
弹跳（B1）开始条件：当天晨检胫骨按压 ≤1/10、单脚跳 10 次无痛；在跑道/木地板/软地面做，不在水泥地。
B1 进阶：W50 2×20s → W51 3×20s → W52 起 3×30s → W53 起最多 3×40s。弹跳后当晚或次晨胫骨按压比平时高 ≥1 分 → 退回上一档；连续两次 → 停弹跳只做 B2。
测试周（W51、W02）组数减半，测试前 2 天内不做。W08 只做 B2、B3。
```

| 顺序 | 动作 | 组数 | 每组目标 | 休息 | 动作备注 |
|---|---|---|---|---|---|
| 1 | B1 Pogo Hops | 3 | 20 秒 | 45 秒 | 前脚掌轻快点地、膝微屈、靠脚踝弹。W50 只做 2 组；时长按模版备注的进阶表调。 |
| 2 | B2 Bent-Knee SL Calf Hold | 3 | 40 秒（每侧） | 45 秒 | 每侧 30–45 秒；扶墙、屈膝 20–30° 踮起后不动。 |
| 3 | B3 Single Leg Glute Bridge | 3 | 12 次（每侧） | 45 秒 | 顶峰夹臀停 1 秒。 |
| 4 | B4 Lateral Band Walk / Clamshell | 2 | 15 次（每侧） | 30 秒 | 臀中肌：防疲劳后骨盆下沉、膝内扣。 |
| 5 | B5 Tibialis Raise | 2 | 15 次 | 30 秒 | 12–15 次，微热即停（RPE 6），第二天有阈值课。 |

### 6. 模版 C：`Marathon - Runner Core`

名称必须完全一致：`Marathon - Runner Core`。

模版备注：
```
周三（阈值课后 2 小时内或晚上），周六选做。15 分钟。练抗伸展、抗旋转、骨盆—内收肌联动。
W08 周三一次、减半；W09 周一或周二一次轻量，赛前 3 天不做。
```

| 顺序 | 动作 | 组数 | 每组目标 | 休息 | 动作备注 |
|---|---|---|---|---|---|
| 1 | C1 Dead Bug | 3 | 12 次（每侧） | 30 秒 | 每侧 10–12 次；下背始终贴地。 |
| 2 | C2 Copenhagen Plank | 3 | 30 秒（每侧） | 30 秒 | 每侧 25–35 秒；先用短力臂（膝盖架凳），2 周无不适再改脚踝架凳。库里没有就用 Side Plank。 |
| 3 | C3 Pallof Press | 3 | 12 次（每侧） | 30 秒 | 每侧 10–12 次；推出后停 2 秒。 |
| 4 | C4 Bird Dog | 2 | 10 次（每侧） | 30 秒 | 对侧伸展停 2 秒。 |

### 7. 检查

1. 打开 `Marathon 2027` 文件夹，确认三个模版都在，名称逐字一致：
   - `Marathon - Legs Heavy`
   - `Marathon - Calf & Activation`
   - `Marathon - Runner Core`
2. 逐个打开模版，核对动作顺序、组数、每组目标、休息时间、动作备注和模版备注，和上面各表一致。
3. 打开 iPhone「健康」App → 右上角头像 → App（或「隐私」→ App）→ Hevy，确认「体能训练」写入权限已打开。
4. 不要为了测试同步去开始一次训练。

### 8. 完成后给我一份报告

- 每个动作是用了库里的（写出库里的确切名称），还是新建的自定义动作。
- 三个模版的截图（每个模版一张或几张，能看到全部动作）。
- 健康权限页截图。
- 没做成的步骤、和描述不一致的界面、遇到的付费提示（原文）。

---

## 给自己的备注（不用发给代理）

- **Hevy 没有日历排课功能**：每周哪天练哪个模版由 `plan/weeks/*.workouts.toml` 推到 Intervals.icu 日历，手机上看 Intervals.icu 就知道今天练什么，再在 Hevy 里打开对应模版开始训练。
- **同步链路**：Hevy 练完 → Apple 健康（体能训练，类型是传统力量训练）→ 和攀岩、游泳同一个渠道进 Intervals.icu（WeightTraining）→ `coach sync`。那个渠道已经在用，不需要代理改动。第一次真正练完后，在训练中心「力量」页确认这次课被识别到了。
- **不要重复记录**：Hevy 练的时候，手表上不要再开一次「体能训练」的力量训练。用 Hevy 自己的 Apple Watch App 可以，它只写一条记录。
- 模版名和 `coach/strength.py` 的 `TEMPLATES` 对应。Apple 健康通常不带 Hevy 的模版名，所以练完记得在「力量」页标一下模版，或者用 `coach log --strength A|B|C`。
- 每周的组数、时长不用改模版：照模版备注里的进阶表，练的时候在 Hevy 里少做一组或改时长即可。只有赛季阶段大调整（如 W07 后）才需要回来改模版。
