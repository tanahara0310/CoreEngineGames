using namespace CoreEngine;

// 沖縄の砂浜を歩き回るプレイヤー
// 足元は高さの表に合わせ、物との当たりはキャラクタコントローラで解く。カメラは後ろから追う
// 広い表と建物の輪郭を渡すと、細かい表の外ではそちらを引き、輪郭の中へは入らない
// canSwim をオンにすると、深い所では水面に浮いて泳ぐ（水面の高さは同じオブジェクトの WaterProbe から取る）
[DisplayName("沖縄の砂浜：プレイヤー")]
class BeachPlayer : ScriptComponent
{
    [ObjectRef] [Tooltip("見た目の人型（Idle / Walk / Run のクリップを持つアニメーター付きの子）")]
    GameObject@ model;

    [ObjectRef] [Tooltip("後ろから追うカメラ")]
    GameObject@ cameraObject;

    [Asset("Json")] [Tooltip("歩ける地面の高さの表（Tools/OkinawaBeach/bake_player_walk.py が書き出す）")]
    string groundData = "Application/Assets/Data/OkinawaBeach/BeachGround.json";

    [Asset("Json")] [Tooltip("groundData の外で引く、広い範囲の高さの表（無ければ空）")]
    string wideGroundData = "";

    [Asset("Json")] [Tooltip("中へ入らない建物の輪郭（無ければ空）")]
    string blockerData = "";

    [Range(0.1f, 1.0f)] [Tooltip("建物の輪郭から離れている距離 m")]
    float blockerRadius = 0.35f;

    [Range(0.5f, 30.0f)] [Tooltip("歩く速さ m/s（1.4 で Walk のクリップの歩幅に合う）")]
    float walkSpeed = 1.4f;

    [Range(1.0f, 80.0f)] [Tooltip("走る速さ m/s（3.5 で Run のクリップの歩幅に合う）")]
    float runSpeed = 3.5f;

    [Range(1.0f, 40.0f)] [Tooltip("速さが変わるときの加速度 m/s²")]
    float acceleration = 14.0f;

    [Range(1.0f, 30.0f)] [Tooltip("進む向きへ体を回す速さ rad/s")]
    float turnSpeed = 12.0f;

    [Range(0.0f, 1.5f)] [Tooltip("入れる水の深さ m（水面は y=0。泳げるときは、ならした水位からの深さがここを越えると波紋を弱め始める）")]
    float maxWaterDepth = 0.45f;

    [Tooltip("深い所で泳ぐ（model に Swim / Tread のクリップが要る）")]
    bool canSwim = false;

    [Range(0.6f, 2.0f)] [Tooltip("泳ぎ始める水の深さ m（水面の高さを 8 秒ならした水位から測る。これより 0.2m 浅くなると立ち、切り替えてから 1 秒は戻さない）")]
    float swimDepth = 1.2f;

    [Range(0.2f, 6.0f)] [Tooltip("泳ぐ速さ m/s")]
    float swimSpeed = 1.1f;

    [Range(0.2f, 12.0f)] [Tooltip("ダッシュの入力で泳ぐ速さ m/s")]
    float swimFastSpeed = 1.8f;

    [Range(0.5f, 20.0f)] [Tooltip("泳いでいるとき、進む向きへ体を回す速さ rad/s")]
    float swimTurnSpeed = 3.5f;

    [Range(0.5f, 2.5f)] [Tooltip("Swim / Tread のクリップで水面に来る高さ（足元から）m")]
    float swimWaterLine = 1.4f;

    [Range(0.0f, 1.0f)] [Tooltip("泳ぎ始める深さで WaterRippleEmitter の波紋の強さに掛ける割合（maxWaterDepth の深さから滑らかに下げる）")]
    float swimRippleScale = 0.25f;

    [Range(0.0f, 1.5f)] [Tooltip("Swim のクリップのとき、足元を地面より下げてよい深さ m（Tread のときは 0.2m）")]
    float swimFloorDrop = 0.6f;

    [Range(0.0f, 1.0f)] [Tooltip("泳いでいるとき、体を波の面の傾きに合わせる割合（立ち泳ぎはこの半分）")]
    float swimTiltFollow = 1.0f;

    [Range(0.0f, 45.0f)] [Tooltip("波に合わせて体を傾ける最大の角度 度")]
    float swimTiltMax = 25.0f;

    [Range(0.1f, 2.0f)] [Tooltip("1m 進むあいだに上れる高さ m")]
    float maxClimb = 0.8f;

    [Range(0.0f, 1.0f)] [Tooltip("アニメーションを切り替えるときに混ぜる時間 s")]
    float blendTime = 0.2f;

    [Range(0.5f, 2.0f)] [Tooltip("カプセルの中心から足元までの高さ m")]
    float footOffset = 0.9f;

    [Range(1.5f, 15.0f)] [Tooltip("カメラの距離 m（ホイールで変えられる）")]
    float cameraDistance = 5.0f;

    [Range(0.0f, 2.0f)] [Tooltip("カメラが見る高さ（カプセルの中心から）m")]
    float lookHeight = 0.65f;

    [Range(0.5f, 6.0f)] [Tooltip("矢印キー・右スティックでカメラを左右に回す速さ rad/s")]
    float cameraTurnSpeed = 2.5f;

    [Range(0.2f, 4.0f)] [Tooltip("矢印キー・右スティックでカメラを上下に回す速さ rad/s")]
    float cameraPitchSpeed = 1.5f;

    [Range(0.0005f, 0.02f)] [Tooltip("右ドラッグでカメラを回す速さ rad/px")]
    float mouseSensitivity = 0.005f;

    private CharacterController@ controller_;
    private Animator@ animator_;

    private GroundGrid ground_;
    private GroundGrid wideGround_;
    private FootprintGrid blockers_;

    private Vector3 moveDirection_ = Vector3(0.0f, 0.0f, 1.0f);
    private float speed_ = 0.0f;
    private float actualSpeed_ = 0.0f;
    private float yaw_ = 0.0f;
    private float cameraYaw_ = 0.0f;
    private float cameraPitch_ = 0.3f;
    private string clip_ = "Idle";
    private bool controlled_ = true;

    private WaterProbe@ probe_;
    private WaterRippleEmitter@ emitter_;
    private float rippleStrength_ = 1.0f;
    private bool rippleKnown_ = false;
    private bool swimming_ = false;
    private float surface_ = 0.0f;
    private float lastGround_ = 0.0f;
    private float heightLift_ = 0.0f;
    private float floorDrop_ = 0.2f;
    private float waterDepth_ = 0.0f;
    private float meanLevel_ = 0.0f;
    private bool levelKnown_ = false;
    private float cameraHeight_ = 0.0f;
    private bool cameraKnown_ = false;
    private float switchHold_ = 0.0f;
    private Vector3 waveNormal_ = Vector3(0.0f, 1.0f, 0.0f);
    private float tiltWeight_ = 0.0f;
    private float modelYaw_ = 0.0f;
    private bool modelKnown_ = false;

    void Start()
    {
        Connect();
        LoadGround();
        SnapToGround();
    }

    void Update()
    {
        const float dt = Time::DeltaTime();
        if (dt <= 0.0f) {
            return;
        }
        if (controlled_) {
            TurnCamera(dt);
        }
        Walk(dt);
        UpdateClip();
        if (controlled_) {
            PlaceCamera(dt);
        }
    }

    void OnScriptReloaded()
    {
        Connect();
        LoadGround();
    }

    // ===== ほかのスクリプトから使う =====

    // 入力で動かし、カメラを追わせるか（false の間は止まって待つ）
    void SetControlled(bool on)
    {
        controlled_ = on;
    }

    bool IsControlled() const
    {
        return controlled_;
    }

    // 実際に進んでいる速さ m/s
    float GetSpeed() const
    {
        return actualSpeed_;
    }

    // 泳いでいるか
    bool IsSwimming() const
    {
        return swimming_;
    }

    // 足元の高さの表を引く（表の外と地面の無い所は false）
    bool GroundHeight(float x, float z, float &out height)
    {
        return GroundAt(x, z, height);
    }

    // (x, z) へ立たせて facing の向きにする。立てない所なら何もせず false
    bool PlaceAt(float x, float z, float facing)
    {
        float ground;
        if (!GroundAt(x, z, ground) || ground < -maxWaterDepth || blockers_.Overlaps(x, z, blockerRadius)) {
            return false;
        }
        owner.transform.position = Vector3(x, ground + footOffset, z);
        speed_ = 0.0f;
        actualSpeed_ = 0.0f;
        lastGround_ = ground;
        swimming_ = false;
        heightLift_ = 0.0f;
        waterDepth_ = meanLevel_ - ground;
        switchHold_ = 0.0f;
        tiltWeight_ = 0.0f;
        cameraKnown_ = false;
        yaw_ = facing;
        cameraYaw_ = facing;
        owner.transform.rotation = Vector3(0.0f, yaw_, 0.0f);
        return true;
    }

    // コントローラとアニメーターを引き、向きと再生中のクリップを今の状態から取る
    private void Connect()
    {
        owner.GetComponent(@controller_);
        if (controller_ !is null && controller_.exists) {
            // 上下は高さの表で決めるので、コントローラには水平の当たりだけを解かせる
            controller_.useGravity = false;
        } else {
            Warn("BeachPlayer: CharacterController が無いので物に当たりません");
        }

        @animator_ = null;
        if (model !is null) {
            @animator_ = model.animator;
        }
        if (animator_ is null || !animator_.exists) {
            Warn("BeachPlayer: model にアニメーターが無いので、歩き・走りのアニメーションを切り替えません");
        } else if (animator_.GetCurrentClipName() != "") {
            clip_ = animator_.GetCurrentClipName();
        }
        if (cameraObject is null) {
            Warn("BeachPlayer: cameraObject が無いのでカメラが追いません");
        }
        owner.GetComponent(@probe_);
        owner.GetComponent(@emitter_);
        if (emitter_ !is null && emitter_.exists && !rippleKnown_) {
            rippleStrength_ = emitter_.strength;
            rippleKnown_ = true;
        }
        if (model !is null && !modelKnown_) {
            modelYaw_ = model.transform.rotation.y;
            modelKnown_ = true;
        }

        yaw_ = owner.transform.rotation.y;
        cameraYaw_ = yaw_;
    }

    // ===== 地面 =====

    private void LoadGround()
    {
        string problem;
        if (!ground_.Load(groundData, problem)) {
            Warn("BeachPlayer: " + problem);
        }
        wideGround_.Clear();
        if (wideGroundData != "" && !wideGround_.Load(wideGroundData, problem)) {
            Warn("BeachPlayer: " + problem);
        }
        blockers_.Clear();
        if (blockerData != "" && !blockers_.Load(blockerData, problem)) {
            Warn("BeachPlayer: " + problem);
        }
    }

    // 細かい表を引き、その外なら広い表を引く（どちらにも無い所は false）
    private bool GroundAt(float x, float z, float &out height)
    {
        if (ground_.Sample(x, z, height)) {
            return true;
        }
        return wideGround_.Sample(x, z, height);
    }

    // そこへ立てるか（表の中・深すぎない・急すぎない・建物の外）
    private bool CanStand(float x, float z, float fromHeight, float distance, float &out height)
    {
        if (!GroundAt(x, z, height)) {
            return false;
        }
        if (height < -maxWaterDepth && !canSwim) {
            return false;
        }
        if (height - fromHeight > maxClimb * distance + 0.02f) {
            return false;
        }
        return !blockers_.Overlaps(x, z, blockerRadius);
    }

    private void SnapToGround()
    {
        const Vector3 position = owner.transform.position;
        float ground;
        if (GroundAt(position.x, position.z, ground)) {
            owner.transform.position = Vector3(position.x, ground + footOffset, position.z);
        }
    }

    // ===== 移動 =====

    private void Walk(float dt)
    {
        // 入力はカメラの向きを前として扱う
        Vector2 stick = Vector2(0.0f, 0.0f);
        if (controlled_) {
            stick = Input::GetAxis2D(
                InputAction::MoveLeft, InputAction::MoveRight,
                InputAction::MoveBack, InputAction::MoveForward);
        }
        const bool pressed = Length(stick) > 0.15f;
        if (pressed) {
            const Vector3 forward = Vector3(sin(cameraYaw_), 0.0f, cos(cameraYaw_));
            const Vector3 right = Vector3(cos(cameraYaw_), 0.0f, -sin(cameraYaw_));
            moveDirection_ = Normalize(forward * stick.y + right * stick.x);
        }

        const bool fast = Input::IsActionPressed(InputAction::Sprint);
        float target = 0.0f;
        if (pressed) {
            if (swimming_) {
                target = fast ? swimFastSpeed : swimSpeed;
            } else {
                target = fast ? runSpeed : walkSpeed;
            }
        }
        speed_ = Approach(speed_, target, acceleration * dt);

        const Vector3 before = owner.transform.position;
        float here;
        if (!GroundAt(before.x, before.z, here)) {
            here = swimming_ ? lastGround_ : before.y - footOffset;
        }
        // 泳いでいる間は、立てる深さに立っているものとして上れる高さを測る
        const float from = swimming_ ? Max(here, meanLevel_ - swimDepth) : here;

        // 立てない所へは進まない。斜めに当たったら、立てる向きの成分だけ進む
        const Vector3 step = Restrict(before, moveDirection_ * (speed_ * dt), from);
        if (controller_ !is null && controller_.exists) {
            controller_.Move(step);
        } else {
            owner.transform.position = before + step;
        }

        Vector3 after = owner.transform.position;
        const float moved = Length(Vector3(after.x - before.x, 0.0f, after.z - before.z));
        float ground;
        if (!CanStand(after.x, after.z, from, moved, ground)) {
            after = before;
            ground = here;
        }
        float height = ground + footOffset;
        if (canSwim) {
            height = FloatHeight(dt, ground, before.y);
        }
        owner.transform.position = Vector3(after.x, height, after.z);

        const float measured = Length(Vector3(after.x - before.x, 0.0f, after.z - before.z)) / dt;
        actualSpeed_ = Lerp(actualSpeed_, measured, Min(1.0f, dt * 12.0f));

        // 進む向きへ体を回す
        if (speed_ > 0.05f) {
            yaw_ = TurnToward(yaw_, atan2(moveDirection_.x, moveDirection_.z), (swimming_ ? swimTurnSpeed : turnSpeed) * dt);
            owner.transform.rotation = Vector3(0.0f, yaw_, 0.0f);
        }
        if (canSwim) {
            TiltModel(dt);
        }
    }

    // ===== 泳ぎ =====

    // 深さで泳ぐか立つかを決め、カプセルの中心の高さを返す（泳いでいる間は水面に浮かせる）
    private float FloatHeight(float dt, float ground, float previousHeight)
    {
        float surface = 0.0f;
        Vector3 normal = Vector3(0.0f, 1.0f, 0.0f);
        if (probe_ !is null && probe_.exists && probe_.inWater) {
            surface = probe_.surfaceHeight;
            normal = probe_.surfaceNormal;
            if (!levelKnown_) {
                surface_ = surface;
                meanLevel_ = surface;
                levelKnown_ = true;
            }
        }
        surface_ = Lerp(surface_, surface, Min(1.0f, dt * 10.0f));
        meanLevel_ = Lerp(meanLevel_, surface, Min(1.0f, dt / 8.0f));
        waveNormal_ = Normalize(Lerp(waveNormal_, normal, Min(1.0f, dt * 4.0f)));
        lastGround_ = ground;

        // 水面の高さを 8 秒ならした水位から地面までの深さで、泳ぐか立つかを決める（切り替えたら 1 秒は戻さない）
        waterDepth_ = meanLevel_ - ground;
        switchHold_ = Max(0.0f, switchHold_ - dt);
        const bool wasSwimming = swimming_;
        if (switchHold_ <= 0.0f) {
            if (!swimming_ && waterDepth_ > swimDepth) {
                swimming_ = true;
            } else if (swimming_ && waterDepth_ < swimDepth - 0.2f) {
                swimming_ = false;
            }
            if (swimming_ != wasSwimming) {
                switchHold_ = 1.0f;
            }
        }

        // 足元を地面より下げてよい深さを、Swim のクリップの間は swimFloorDrop、それ以外は 0.2m へ寄せる
        floorDrop_ = Approach(floorDrop_, (swimming_ && clip_ != "Tread") ? swimFloorDrop : 0.2f, 0.5f * dt);

        float height = ground + footOffset;
        if (swimming_) {
            // 足元を水面から swimWaterLine 下に置く。下限は地面の floorDrop_ 下
            height = Max(surface_ - swimWaterLine, ground - floorDrop_) + footOffset;
        }

        // 泳ぐ・立つが切り替わった高さの差は、切り替わる前の高さから寄せていく
        if (swimming_ != wasSwimming) {
            heightLift_ = previousHeight - height;
        }
        if (heightLift_ != 0.0f) {
            heightLift_ = Approach(heightLift_, 0.0f, Max(0.3f, abs(heightLift_) * 3.0f) * dt);
        }
        ApplyRipple();
        return height + heightLift_;
    }

    // 波紋の強さを、ならした水位からの深さが maxWaterDepth で元の強さ、swimDepth 以上で swimRippleScale 倍になるよう滑らかに変える
    private void ApplyRipple()
    {
        if (emitter_ is null || !emitter_.exists) {
            return;
        }
        const float span = Max(0.01f, swimDepth - maxWaterDepth);
        const float t = Clamp((waterDepth_ - maxWaterDepth) / span, 0.0f, 1.0f);
        const float blend = t * t * (3.0f - 2.0f * t);
        emitter_.strength = rippleStrength_ * Lerp(1.0f, swimRippleScale, blend);
    }

    // 泳いでいる間は、見た目の人型を足元から swimWaterLine の点を中心に回して、波の面の傾きへ合わせる
    private void TiltModel(float dt)
    {
        if (model is null) {
            return;
        }
        float target = 0.0f;
        if (swimming_) {
            target = clip_ == "Tread" ? swimTiltFollow * 0.5f : swimTiltFollow;
        }
        tiltWeight_ = Approach(tiltWeight_, target, 2.0f * dt);

        // 波の面の向きを、プレイヤーから見た向き（前が +z・右が +x）に直す
        const float s = sin(yaw_);
        const float c = cos(yaw_);
        const Vector3 wave = Vector3(waveNormal_.x * c - waveNormal_.z * s, waveNormal_.y, waveNormal_.x * s + waveNormal_.z * c);
        Vector3 up = Normalize(Lerp(Vector3(0.0f, 1.0f, 0.0f), wave, tiltWeight_));
        // 傾きは swimTiltMax 度までに抑える
        const float maxTilt = swimTiltMax * 3.14159265f / 180.0f;
        if (up.y < cos(maxTilt)) {
            const float side = Max(0.0001f, Length(Vector3(up.x, 0.0f, up.z)));
            up = Vector3(up.x / side * sin(maxTilt), cos(maxTilt), up.z / side * sin(maxTilt));
        }
        const float pitch = asin(Clamp(up.z, -1.0f, 1.0f));
        const float roll = atan2(-up.x, up.y);
        model.transform.rotation = TiltedRotation(modelYaw_, pitch, roll);
        // 足元から swimWaterLine の点が動かないよう、回した分だけ置き直す
        model.transform.position = Vector3(-swimWaterLine * up.x, swimWaterLine * (1.0f - up.y) - footOffset, -swimWaterLine * up.z);
    }

    // y 軸まわり baseYaw の後に、親の x 軸まわり pitch・親の z 軸まわり roll と回す向きを、Transform のオイラー角（x・y・z の順に回す）に直す
    private Vector3 TiltedRotation(float baseYaw, float pitch, float roll)
    {
        const float c = cos(baseYaw);
        const float s = sin(baseYaw);
        const float ca = cos(pitch);
        const float sa = sin(pitch);
        const float cb = cos(roll);
        const float sb = sin(roll);
        const float m00 = c * cb - s * sa * sb;
        const float m01 = c * sb + s * sa * cb;
        const float m02 = -s * ca;
        const float m10 = -ca * sb;
        const float m11 = ca * cb;
        const float m12 = sa;
        const float m20 = s * cb + c * sa * sb;
        const float m21 = s * sb - c * sa * cb;
        const float m22 = c * ca;
        const float x = atan2(m12, m22);
        const float y = atan2(-m02, sqrt(m00 * m00 + m01 * m01));
        const float sx = sin(x);
        const float cx = cos(x);
        const float z = atan2(sx * m20 - cx * m10, cx * m11 - sx * m21);
        return Vector3(x, y, z);
    }

    private Vector3 Restrict(const Vector3 &in from, const Vector3 &in step, float here)
    {
        const float length = Length(step);
        if (length <= 0.0f) {
            return step;
        }
        float height;
        if (CanStand(from.x + step.x, from.z + step.z, here, length, height)) {
            return step;
        }
        if (abs(step.x) > abs(step.z)) {
            if (CanStand(from.x + step.x, from.z, here, abs(step.x), height)) { return Vector3(step.x, 0.0f, 0.0f); }
            if (CanStand(from.x, from.z + step.z, here, abs(step.z), height)) { return Vector3(0.0f, 0.0f, step.z); }
        } else {
            if (CanStand(from.x, from.z + step.z, here, abs(step.z), height)) { return Vector3(0.0f, 0.0f, step.z); }
            if (CanStand(from.x + step.x, from.z, here, abs(step.x), height)) { return Vector3(step.x, 0.0f, 0.0f); }
        }
        return Vector3(0.0f, 0.0f, 0.0f);
    }

    // ===== アニメーション =====

    // 実際に進んだ速さでクリップを選ぶ（境目で行き来しないよう、上げるときと下げるときで境を変える）
    private void UpdateClip()
    {
        if (animator_ is null || !animator_.exists) {
            return;
        }
        const float runLine = (walkSpeed + runSpeed) * 0.5f;
        const bool swimClip = clip_ == "Swim" || clip_ == "Tread";
        string next = clip_;
        if (swimming_) {
            if (clip_ == "Swim") {
                if (actualSpeed_ < 0.15f) { next = "Tread"; }
            } else if (clip_ == "Tread") {
                if (actualSpeed_ > 0.3f) { next = "Swim"; }
            } else {
                next = actualSpeed_ > 0.3f ? "Swim" : "Tread";
            }
        } else if (swimClip) {
            if (actualSpeed_ > runLine) { next = "Run"; }
            else if (actualSpeed_ > 0.35f) { next = "Walk"; }
            else { next = "Idle"; }
        } else if (clip_ == "Idle") {
            if (actualSpeed_ > runLine) { next = "Run"; }
            else if (actualSpeed_ > 0.35f) { next = "Walk"; }
        } else if (clip_ == "Walk") {
            if (actualSpeed_ < 0.2f) { next = "Idle"; }
            else if (actualSpeed_ > runLine + 0.1f) { next = "Run"; }
        } else {
            if (actualSpeed_ < 0.2f) { next = "Idle"; }
            else if (actualSpeed_ < runLine - 0.1f) { next = "Walk"; }
        }
        // 切り替えは変わったときだけ（同じ名前を渡し続けると毎回頭から再生し直す）。泳ぎとの行き来は 0.4 秒以上かけて混ぜる
        const float blend = (swimClip || swimming_) ? Max(blendTime, 0.4f) : blendTime;
        if (next != clip_ && animator_.SwitchWithBlend(next, blend, true)) {
            clip_ = next;
        }
        // Swim は進む速さ ÷ swimSpeed の速さで再生する
        if (canSwim) {
            animator_.speed = clip_ == "Swim" ? Clamp(actualSpeed_ / swimSpeed, 0.7f, 1.8f) : 1.0f;
        }
    }

    // ===== カメラ =====

    // 視点の操作（矢印キー・右スティック）と右ドラッグで回し、ホイールで寄る
    private void TurnCamera(float dt)
    {
        const Vector2 look = Input::GetAxis2D(
            InputAction::LookLeft, InputAction::LookRight,
            InputAction::LookDown, InputAction::LookUp);
        cameraYaw_ += look.x * cameraTurnSpeed * dt;
        cameraPitch_ -= look.y * cameraPitchSpeed * dt;

        if (Input::IsPointerOverGame()) {
            if (Input::IsMouseButtonPressed(MouseButton::Right)) {
                const Vector2 delta = Input::GetMouseDelta();
                cameraYaw_ += delta.x * mouseSensitivity;
                cameraPitch_ += delta.y * mouseSensitivity;
            }
            cameraDistance = Clamp(cameraDistance - Input::GetWheelDelta() * 0.5f, 1.5f, 15.0f);
        }
        cameraPitch_ = Clamp(cameraPitch_, -0.15f, 1.2f);
    }

    // カメラの構図はオブジェクトの Transform が持つので、そちらへ書く
    private void PlaceCamera(float dt)
    {
        if (cameraObject is null) {
            return;
        }
        // 泳いでいる間は、カメラの高さを体の上下より遅らせて追わせ、波で上下する体が画面でわかるようにする
        const Vector3 body = owner.transform.position;
        if (!canSwim || !cameraKnown_) {
            cameraHeight_ = body.y;
            cameraKnown_ = true;
        } else {
            cameraHeight_ = Lerp(cameraHeight_, body.y, Min(1.0f, dt * (swimming_ ? 1.5f : 12.0f)));
        }
        const Vector3 target = Vector3(body.x, cameraHeight_ + lookHeight, body.z);
        const float flat = cos(cameraPitch_);
        Vector3 eye = target - Vector3(sin(cameraYaw_) * flat, -sin(cameraPitch_), cos(cameraYaw_) * flat) * cameraDistance;

        // 砂と水面より下へは潜らせない（泳げるときの水面は、体の所の波の高さ）
        float floorHeight = canSwim ? surface_ : 0.0f;
        float ground;
        if (GroundAt(eye.x, eye.z, ground)) {
            floorHeight = Max(floorHeight, ground);
        }
        eye.y = Max(eye.y, floorHeight + 0.4f);

        const Vector3 view = target - eye;
        cameraObject.transform.position = eye;
        cameraObject.transform.rotation = Vector3(atan2(-view.y, Length(Vector3(view.x, 0.0f, view.z))), atan2(view.x, view.z), 0.0f);
    }

    // ===== 計算 =====

    private float Approach(float value, float target, float amount)
    {
        if (value < target) {
            return Min(value + amount, target);
        }
        return Max(value - amount, target);
    }

    // 角度を近い回り方で target へ amount だけ寄せる
    private float TurnToward(float angle, float target, float amount)
    {
        const float pi = 3.14159265f;
        float diff = fmod(target - angle + pi, pi * 2.0f);
        if (diff < 0.0f) {
            diff += pi * 2.0f;
        }
        diff -= pi;
        if (abs(diff) <= amount) {
            return target;
        }
        return angle + (diff > 0.0f ? amount : -amount);
    }
}
