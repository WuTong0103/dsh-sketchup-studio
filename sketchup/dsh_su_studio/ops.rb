# dsh_handlers.rb -- DSH <-> SketchUp 桥接插件（命令实现层）
#
# 这一层是**可热重载**的：改完这个文件，发一条 {"action":"reload"} 就从磁盘重新加载，
# 不需要重启 SketchUp。所以我把所有命令逻辑都放这里，尽量少让你重启。
#
# 每条命令的返回值会被序列化成 JSON 回传给 DSH。设计原则：
#   1. 返回值必须"自解释"——带了哪些参数、影响了几何、当前模型规模，一眼能看懂发生了什么
#   2. 大输出自动截断，避免把 DSH 的上下文（和 token）吃掉
#   3. 破坏性动作可选 preview（执行后立刻撤销），先看效果再决定要不要留下

# ============================================================================
# ops.rb — 命令实现层（sketchup 侧）
# ----------------------------------------------------------------------------
# 合并来源：dsh-sketchup-bridge 0.7.0 的 dsh_handlers.rb（MIT，Copyright (c) 2026
# DSH SketchUp Bridge contributors）。改动点：
#   · 命名空间 Ops → DSH::SuStudio::Ops
#   · 工作区/端口改为读插件写的 config.json（不再向上找 sk_client.py）
#   · 去掉接手指南硬门（briefing）—— 新插件用 skill 承载这些知识
#   · eval 回传 $dsh_result（与 dsh-su 的 su_run/su_eval 约定一致）
#   · shot 支持绝对 path（供 su_capture 用）与 zoom
# 保留：毫米约定、preview 干跑、撤销判据、热重载、output 截断等全部实测语义。
# ============================================================================

module DSH
  module SuStudio
    module Ops
    # ── 工作区定位（读插件写的 config.json，不猜路径）──────────────────
    #
    # 合并说明：原来的四步定位是为了「从插件目录向上找 sk_client.py」——
    # 那是 zip 项目的目录布局。合并后由 Node 侧在 su_ensure/su_install_extension
    # 时写 %LOCALAPPDATA%\dsh-su-studio\config.json（{port, workspace, shots}），
    # 这里读同一份文件，保证桥和插件永远指向同一个工作区。
    # 兜底顺序：config.json → ENV DSH_WORKSPACE → 插件目录旁的 sketchup-bridge/。
    module Paths
      module_function

      def data_dir
        base = ENV['LOCALAPPDATA'] || ENV['TEMP'] || '.'
        File.join(base.tr('\\', '/'), 'dsh-su-studio')
      end

      def config_path
        File.join(data_dir, 'config.json')
      end

      def config
        require 'json'
        return {} unless File.file?(config_path)
        JSON.parse(File.read(config_path, encoding: 'UTF-8')) || {}
      rescue StandardError
        {}
      end

      def workspace
        cfg = config
        ws = cfg['workspace'].to_s.tr('\\', '/')
        ws = ENV['DSH_WORKSPACE'].to_s.tr('\\', '/') if ws.empty?
        # 没有 config 时退到一个临时工作区（而不是猜用户目录）——这样至少不会
        # 把产物悄悄写进 SketchUp 的安装目录；同时 su_status 会显示 workspace。
        ws = File.join((ENV['TEMP'] || '.').tr('\\', '/'), 'dsh-su-studio-workspace') if ws.empty?
        ws
      end

      def shots
        cfg = config
        s = cfg['shots'].to_s.tr('\\', '/')
        s = File.join(workspace, 'shots') if s.empty?
        s
      end

      def resolve
        { home: workspace, project: workspace, shots: shots,
          config: config_path, derived: config.empty? }
      end
    end

    MAX_LIST = 80
    MAX_STR  = 20_000   # 73 个构件的 build 摘要约 7 KB，4000 会把 JSON 截断

    ACTIONS = {}

    module_function

    # ---------------------------------------------------------------- 工具

    def model
      m = Sketchup.active_model
      raise Error.new('no_model', '当前没有打开的模型') unless m
      m
    end

    # SketchUp 内部单位是英寸，对外一律毫米
    def to_mm(inches)
      (inches.to_f * 25.4).round(2)
    end

    def clamp_str(s, limit = MAX_STR)
      s = s.to_s
      return s if s.length <= limit
      "#{s[0, limit]}\n...[截断 #{s.length - limit} 字符]"
    end

    def bbox_info(bb)
      return nil unless bb && bb.valid?
      {
        min_mm: bb.min.to_a.map { |v| to_mm(v) },
        max_mm: bb.max.to_a.map { |v| to_mm(v) },
        size_mm: [to_mm(bb.width), to_mm(bb.height), to_mm(bb.depth)]
      }
    end

    def entity_row(e)
      row = { type: e.typename }
      row[:name] = e.name if e.respond_to?(:name) && e.name && !e.name.empty?
      row[:id] = e.entityID if e.respond_to?(:entityID)
      if e.respond_to?(:bounds)
        bb = e.bounds
        row[:size_mm] = [to_mm(bb.width), to_mm(bb.height), to_mm(bb.depth)] if bb && bb.valid?
        row[:min_mm]  = bb.min.to_a.map { |v| to_mm(v) } if bb && bb.valid?
      end
      if e.respond_to?(:material) && e.material
        row[:material] = e.material.display_name
      end
      if e.is_a?(Sketchup::Group) || e.is_a?(Sketchup::ComponentInstance)
        row[:definition] = e.definition.name
        row[:children] = e.definition.entities.length
      end
      row[:faces] = e.definition.entities.grep(Sketchup::Face).length if e.is_a?(Sketchup::ComponentInstance)
      row
    end

    def entity_by_id(m, id)
      m.find_entity_by_id(id) || (raise Error.new('not_found', "找不到 entityID=#{id}"))
    end

    def safe_name(e)
      n = (e.respond_to?(:name) ? e.name.to_s : '')
      n.empty? ? e.typename : n
    end

    # 路径是否在工作区内（纵深防护；不是代码沙箱）。
    #
    # su_run / su_eval 可以在 SketchUp 进程内执行任意 Ruby，拥有当前用户
    # 的全部文件权限。本函数只保护"文件工具参数"不被路径穿越/符号链接/
    # Windows 目录联接带到工作区之外；它不能限制恶意 Ruby 代码。
    #
    # 规则：
    #   · 空路径、非法路径、任何解析异常 → 拒绝（fail closed）；
    #   · 已存在目标：File.realpath 解析所有 symlink / junction；
    #   · 不存在的目标：向上找到最近的已存在祖先做 realpath，再拼回剩余段；
    #   · 悬挂的 symlink / junction → 拒绝；
    #   · Windows 下盘符与路径大小写不敏感，统一用 "/" 比较。
    def path_guard_windows?
      File::ALT_SEPARATOR == '\\' || RUBY_PLATFORM.to_s =~ /mswin|mingw|cygwin/i
    end

    # 仅用于比较的规范化：统一分隔符、Windows 下折叠大小写、去掉末尾斜杠。
    def normalize_guard_path(path)
      s = path.to_s.tr('\\', '/')
      s = s.gsub(%r{/+}, '/')
      s = s.downcase if path_guard_windows?
      if s.length > 1 && s.end_with?('/') && s !~ %r{\A[a-z]:/\z}
        s = s.sub(%r{/+\z}, '')
      end
      s
    end

    def path_within_guard?(root, candidate)
      r = normalize_guard_path(root)
      c = normalize_guard_path(candidate)
      return false if r.empty? || c.empty?
      prefix = r.end_with?('/') ? r : "#{r}/"
      c == r || c.start_with?(prefix)
    end

    # 把不存在目标的最近已存在祖先进 realpath，再拼回剩余路径段。
    # 无法证明安全（解析异常 / 悬挂链接 / 达到根仍失败）→ nil。
    def canonical_path_for_guard(path)
      raw = path.to_s
      return nil if raw.empty? || raw.include?("\0")
      begin
        cursor = File.expand_path(raw.tr('\\', '/'))
      rescue StandardError
        return nil
      end
      suffix = []
      loop do
        begin
          real = File.realpath(cursor)
          # 不存在的剩余段只能挂在目录下面；挂在已存在的文件下不是合法目标。
          return nil if !suffix.empty? && !File.directory?(cursor)
          return File.expand_path(File.join(real, *suffix.reverse))
        rescue Errno::ENOENT, Errno::ENOTDIR
          # 悬挂链接（含指向不存在目标的目录联接）不能当作普通"新文件"放行。
          begin
            return nil if File.symlink?(cursor)
          rescue StandardError
            return nil
          end
          parent = File.dirname(cursor)
          return nil if parent == cursor
          suffix << File.basename(cursor)
          cursor = parent
        rescue StandardError
          return nil
        end
      end
    end

    def inside_workspace?(path)
      return false if path.nil? || path.to_s.empty?
      ws = File.realpath(Paths.workspace.to_s.tr('\\', '/'))
      return false unless File.directory?(ws)
      candidate = canonical_path_for_guard(path)
      return false if candidate.nil?
      path_within_guard?(ws, candidate)
    rescue StandardError
      # 守卫自身无法完成判断时一律拒绝（不能 fail open）。
      false
    end

    # allow_outside 只有显式布尔 true 才生效；"true"/1 等一律不算。
    def allow_outside?(args)
      args.is_a?(Hash) && args['allow_outside'] == true
    end

    def capture
      cap = Capture.new
      cap.orig = $stdout
      $stdout = cap
      cap
    end

    def release(cap)
      $stdout = cap.orig if cap.orig
      nil
    end

    # 从异常里提炼出对修复有用的信息：跳过 SketchUp 内部帧
    def trace_of(e, limit = 8)
      (e.backtrace || []).reject { |l| l.include?('RubyStdLib') }.first(limit)
    end

    # ---------------------------------------------------- 变更检测（踩过坑）
    #
    # 原实现用 model.undo_stack_length / active_operations 判断"这次改动生效没"，
    # 但 **SketchUp 2026 里这两个方法根本不存在**（respond_to? 只有 start_operation）。
    # 结果 changed 永远为 false——明明建了三个物体却报"未改动"。
    # 一个会说谎的准确性指标比没有指标更糟，所以改成统计真实可读的模型指标。

    SNAPSHOT_KEYS = %w[entities faces edges groups components images materials definitions].freeze

    def counts_of(collection)
      {
        'entities' => collection.length,
        'faces' => collection.grep(Sketchup::Face).length,
        'edges' => collection.grep(Sketchup::Edge).length,
        'groups' => collection.grep(Sketchup::Group).length,
        'components' => collection.grep(Sketchup::ComponentInstance).length,
        'images' => collection.grep(Sketchup::Image).length
      }
    rescue StandardError
      { 'entities' => -1 }
    end

    def snapshot(m)
      snap = counts_of(m.entities)
      snap['materials'] = (m.materials.length rescue -1)
      snap['definitions'] = (m.definitions.length rescue -1)
      snap
    rescue StandardError
      {}
    end

    def diff_of(before, after)
      return {} unless before.is_a?(Hash) && after.is_a?(Hash)
      keys = (before.keys | after.keys)
      keys.each_with_object({}) do |k, acc|
        b = before[k]
        a = after[k]
        acc[k] = a - b if b.is_a?(Integer) && a.is_a?(Integer) && a != b
      end
    end

    # ---------------------------------------------------------------- 命令

    ACTIONS['ping'] = lambda do |_srv, _args|
      m = Sketchup.active_model
      {
        pong: true,
        version: VERSION,
        ruby: RUBY_VERSION,
        sketchup: Sketchup.version,
        platform: (Sketchup.respond_to?(:platform) ? Sketchup.platform.to_s : 'unknown'),
        units: 'mm',
        port: (DSH::SuStudio::PORT rescue nil),
        pid: Process.pid,
        has_model: !m.nil?,
        model_title: (m.title rescue nil),
        workspace: Paths.workspace,
        actions: ACTIONS.keys.sort
      }
    end

    ACTIONS['status'] = lambda do |srv, _args|
      st = srv.status.dup
      m = Sketchup.active_model
      st[:model] = m ? (m.path.to_s.empty? ? '(未保存)' : m.path) : '(无模型)'
      st[:modified] = m ? m.modified? : nil
      st[:handlers_loaded] = true
      st
    end

    ACTIONS['reload'] = lambda do |_srv, _args|
      DSH::SuStudio.reload_ops
    end

    # 执行任意 Ruby。这是最常用的一条命令。
    # args:
    #   code    : String 或 String[]（数组按顺序执行，逐个收集非 nil 返回值）
    #   undo    : 默认 true —— 整段包进一个 SketchUp 操作，撤销时是一步
    #   op_name : 出现在"撤销"菜单里的名字
    #   preview : true 则执行完立刻撤销（干跑），只回传发生了什么
    #   print   : true 则把最后一个非 nil 返回值也回传
    ACTIONS['eval'] = lambda do |_srv, args|
      m = model
      code = args['code']
      code = [code] if code.is_a?(String)
      raise Error.new('bad_args', 'code 必须是字符串或字符串数组') unless code.is_a?(Array)
      code = code.map(&:to_s)

      preview  = args['preview'] ? true : false
      # preview 必须在一个可回滚的 operation 里执行；否则无法安全恢复。
      use_op   = preview || (args.key?('undo') ? (args['undo'] ? true : false) : true)
      op_name  = (args['op_name'] || 'DSH').to_s
      want_val = args['print'] ? true : false

      $dsh_result = nil
      before = snapshot(m)

      cap = capture
      results = {}
      err = nil
      op_started = false
      op_closed = false
      op_aborted = false
      after_would_be = nil
      t0 = Time.now
      begin
        if use_op
          op_started = m.start_operation(op_name, true) ? true : false
        end
        code.each_with_index do |src, i|
          unless src.strip.empty?
            r = eval(src, TOPLEVEL_BINDING, "dsh(#{i})", 1) # rubocop:disable Security/Eval
            results[i] = r unless r.nil?
          end
        end
        # preview：在回滚之前记录"如果保留改动会是什么样"的快照。
        after_would_be = snapshot(m) if preview
      rescue Exception => e # rubocop:disable Lint/RescueException
        err = e
      ensure
        if use_op && op_started
          begin
            if err.nil? && !preview
              m.commit_operation
              op_closed = true
            else
              # preview 和出错都直接 abort：abort_operation 会真正回滚改动，
              # 不碰之前的撤销记录（不能在这里调用 Sketchup.undo——那会撤销
              # 上一个操作；若上一步是 DAE 导入，还可能在 SketchUp 2026.2.243
              # 上引发原生崩溃）。
              m.abort_operation
              op_aborted = true
            end
          rescue StandardError
            nil
          end
        end
        release(cap)
      end

      if err
        # 出错时把已经产生的输出也带回去，方便定位
        raise Error.new('ruby_error',
                                   "#{err.class}: #{err.message}\n#{trace_of(err).join("\n")}")
      end

      after = preview ? (after_would_be || snapshot(m)) : snapshot(m)
      delta = diff_of(before, after)
      changed = !delta.empty?

      undo_note = nil
      if preview
        if op_aborted
          undo_note = if changed
                        "已回滚（preview 干跑，回滚了 #{delta.inspect}）"
                      else
                        'preview 未产生可撤销的变化（模型未改变）'
                      end
        else
          undo_note = 'preview 回滚失败：operation 未能正常 abort——改动可能仍在，请检查模型！'
        end
      end

      out = {
        ms: ((Time.now - t0) * 1000).round(1),
        changed: changed,
        delta: delta,
        counts_before: before,
        counts_after: after,
        operation: { name: op_name, wrapped: use_op, started: op_started, committed: op_closed, aborted: op_aborted },
        preview: preview,
        output: clamp_str(cap.digest),
        model_entities: after['entities'],
        selection: m.selection.length,
        result: $dsh_result
      }
      out[:preview_undo] = undo_note if preview
      if want_val && !results.empty?
        out[:values] = results.map { |k, v| [k, clamp_str(v.inspect, 2000)] }.to_h
      end
      out
    end

    # 探查模型。args: scope = all|selection|top|containers, limit, depth, bbox
    ACTIONS['info'] = lambda do |_srv, args|
      m = model
      scope = (args['scope'] || 'top').to_s
      limit = (args['limit'] || 40).to_i
      depth = (args['depth'] || 1).to_i

      ents =
        case scope
        when 'selection' then m.selection.to_a
        when 'all'       then m.entities.to_a
        when 'faces'     then m.entities.grep(Sketchup::Face)
        when 'edges'     then m.entities.grep(Sketchup::Edge)
        else m.entities.to_a
        end

      rows = ents.first(limit).map { |e| entity_row(e) }
      lists = {}
      begin
        lists[:tags] = m.layers.map(&:name).first(40)
      rescue StandardError
        lists[:tags] = []
      end
      begin
        lists[:materials] = m.materials.map(&:display_name).first(40)
      rescue StandardError
        lists[:materials] = []
      end
      begin
        lists[:scenes] = m.pages.map(&:name).first(40)
      rescue StandardError
        lists[:scenes] = []
      end

      cam = m.active_view.camera
      data = {
        scope: scope,
        total_in_scope: ents.length,
        shown: rows.length,
        entities: rows,
        counts: {
          top_level: m.entities.length,
          groups: m.entities.grep(Sketchup::Group).length,
          components: m.entities.grep(Sketchup::ComponentInstance).length,
          faces: m.entities.grep(Sketchup::Face).length,
          edges: m.entities.grep(Sketchup::Edge).length,
          definitions: m.definitions.length
        },
        model_bbox: bbox_info(m.bounds),
        selection: m.selection.to_a.first(20).map { |e| safe_name(e) },
        camera: {
          eye_mm: cam.eye.to_a.map { |v| to_mm(v) },
          target_mm: cam.target.to_a.map { |v| to_mm(v) },
          up: cam.up.to_a,
          perspective: cam.perspective?,
          fov: cam.perspective? ? cam.fov : nil
        },
        lists: lists,
        depth: depth
      }
      data[:truncated] = ents.length > rows.length
      data
    end

    # ---------------------------------------------------------------- 贴图 / 相机
    def vec_from(value, fallback = nil)
      a = Array(value).map(&:to_f)
      return fallback if a.length != 3
      Geom::Vector3d.new(a[0], a[1], a[2])
    rescue StandardError
      fallback
    end

    def scale_vec(v, s)
      Geom::Vector3d.new(v.x * s, v.y * s, v.z * s)
    end

    def mm_point(a)
      raise Error.new('bad_args', 'point must be [x,y,z] mm') unless a.is_a?(Array) && a.length == 3
      Geom::Point3d.new(a[0].to_f / 25.4, a[1].to_f / 25.4, a[2].to_f / 25.4)
    end

    def camera_info(cam)
      {
        'eye_mm' => cam.eye.to_a.map { |v| to_mm(v) },
        'target_mm' => cam.target.to_a.map { |v| to_mm(v) },
        'up' => cam.up.to_a,
        'perspective' => cam.perspective?,
        'fov' => (cam.fov rescue nil),
        'ortho_height_mm' => (cam.perspective? ? nil : (cam.respond_to?(:height) ? to_mm(cam.height) : nil))
      }
    end

    def collect_face_refs(entities, tr = Geom::Transformation.new, path = '', depth = 0, out = [], max = 800)
      return out if depth > 8 || out.length >= max
      entities.each do |e|
        break if out.length >= max
        if e.is_a?(Sketchup::Face)
          out << { 'face' => e, 'tr' => tr, 'path' => path }
        elsif e.is_a?(Sketchup::Group) || e.is_a?(Sketchup::ComponentInstance)
          name = (e.respond_to?(:name) ? e.name.to_s : '')
          name = "#{e.typename}##{e.entityID}" if name.empty?
          collect_face_refs(e.definition.entities, tr * e.transformation,
                            path.empty? ? name : "#{path}/#{name}", depth + 1, out, max)
        end
      end
      out
    end

    def texture_name(face)
      mat = face.material || face.back_material
      return nil unless mat
      tex = (mat.texture rescue nil)
      return nil unless tex
      { 'material' => mat.display_name, 'texture' => (tex.filename rescue tex.to_s),
        'width' => (tex.width rescue nil), 'height' => (tex.height rescue nil) }
    end

    ACTIONS['texture'] = lambda do |_srv, args|
      m = model
      action = (args['mode'] || args['action'] || 'list').to_s
      max = [(args['max'] || 500).to_i, 2000].min
      group_filter = args['group'].to_s
      refs = collect_face_refs(m.entities, Geom::Transformation.new, '', 0, [], max)
      refs = refs.select { |r| r['path'].include?(group_filter) } unless group_filter.empty?
      ids = Array(args['ids']).map { |v| v.to_i }
      refs = refs.select { |r| ids.include?(r['face'].entityID) } unless ids.empty?

      if action == 'list'
        rows = []
        refs.each do |r|
          f = r['face']
          t = texture_name(f)
          next unless t
          mat = f.material || f.back_material
          rows << {
            'face_id' => f.entityID, 'path' => r['path'], 'material' => t['material'],
            'texture' => t['texture'], 'width' => t['width'], 'height' => t['height'],
            'area_mm2' => (f.area * 25.4 * 25.4).round(1),
            'normal' => f.normal.to_a.map { |v| v.round(6) }
          }
        end
        return { 'action' => 'list', 'faces' => rows.first(max), 'total' => rows.length,
                 'note' => '只列出有贴图的面；apply 只改这些面的 UV，不动结构' }
      end

      material_name = args['material'].to_s
      target_mat = material_name.empty? ? nil : m.materials[material_name]
      u = vec_from(args['u_axis'], Geom::Vector3d.new(1, 0, 0))
      v = vec_from(args['v_axis'], nil)
      rot = (args['rotation_deg'] || 0).to_f * Math::PI / 180.0
      cu = Math.cos(rot); su = Math.sin(rot)
      flip_u = args['flip_u'] ? -1.0 : 1.0
      flip_v = args['flip_v'] ? -1.0 : 1.0
      applied = 0; skipped = 0; errors = []
      m.start_operation('DSH texture UV', true)
      begin

      refs.each do |r|
        f = r['face']
        mat = target_mat || f.material || f.back_material
        unless mat && (mat.texture rescue nil)
          skipped += 1
          next
        end
        begin
          pts = f.outer_loop.vertices.map { |vert| r['tr'] * vert.position }
          next if pts.length < 3
          if pts.length > 4
            errors << "face #{f.entityID}: n-gon >4 points unsupported; triangulate/split first"
            skipped += 1
            next
          end
          n = (r['tr'] * f.normal)
          n = Geom::Vector3d.new(n.x, n.y, n.z).normalize
          uu = Geom::Vector3d.new(u.x, u.y, u.z)
          uu = uu - scale_vec(n, uu.dot(n))
          uu = Geom::Vector3d.new(1, 0, 0) if uu.length < 1e-9
          uu = uu.normalize
          vv = if v
                 vv0 = Geom::Vector3d.new(v.x, v.y, v.z)
                 vv0 = vv0 - scale_vec(n, vv0.dot(n))
                 vv0.length < 1e-9 ? n.cross(uu) : vv0.normalize
               else
                 n.cross(uu)
               end
          vv = vv.normalize
          coords = pts.map { |p| [p.x.to_f * uu.x + p.y.to_f * uu.y + p.z.to_f * uu.z,
                                  p.x.to_f * vv.x + p.y.to_f * vv.y + p.z.to_f * vv.z] }
          us = coords.map { |c| c[0] }; vs = coords.map { |c| c[1] }
          umin = us.min; vmin = vs.min
          du = (us.max - umin); dv = (vs.max - vmin)
          du = 1.0 if du.abs < 1e-9
          dv = 1.0 if dv.abs < 1e-9
          uvs = coords.map do |c|
            a = ((c[0] - umin) / du - 0.5) * flip_u
            b = ((c[1] - vmin) / dv - 0.5) * flip_v
            ra = a * cu - b * su + 0.5
            rb = a * su + b * cu + 0.5
            [ra, rb]
          end
          pairs = []
          pts.each_with_index do |p, i|
            pairs << p
            pairs << Geom::Point3d.new(uvs[i][0], uvs[i][1], 0)
          end
          f.position_material(mat, pairs, true)
          applied += 1
        rescue StandardError => e
          errors << "face #{f.entityID}: #{e.class}: #{e.message}"
        end
      end

      preview = args['preview'] ? true : false
      if preview
        m.abort_operation
      else
        m.commit_operation
      end
      { 'action' => 'apply', 'preview' => preview,
        'applied' => applied, 'skipped' => skipped,
        'errors' => errors.first(20), 'group' => group_filter,
        'material' => material_name,
        'note' => preview ? 'preview：UV 已计算并撤销，模型未改变' : '已只改目标面的 UV；结构/材质/相机未动' }
      rescue Exception
        m.abort_operation
        raise
      end
    end

    ACTIONS['camera'] = lambda do |_srv, args|
      m = model
      v = m.active_view
      action = (args['mode'] || args['action'] || 'get').to_s
      store_name = (args['name'] || 'default').to_s

      if action == 'get'
        return { 'action' => 'get', 'camera' => camera_info(v.camera) }
      end

      if action == 'save'
        # 存到 data 目录，不写进 .skp：不给文档打 modified 标记，也不污染模型属性。
        path = File.join(Paths.data_dir, 'cameras.json')
        store = {}
        if File.file?(path)
          begin
            parsed = JSON.parse(File.read(path))
            store = parsed if parsed.is_a?(Hash)
          rescue StandardError
            store = {}
          end
        end
        store[store_name] = camera_info(v.camera)
        File.write(path, JSON.pretty_generate(store))
        return { 'action' => 'save', 'name' => store_name, 'path' => path,
                 'camera' => camera_info(v.camera) }
      end

      if action == 'restore'
        path = File.join(Paths.data_dir, 'cameras.json')
        data = nil
        if File.file?(path)
          begin
            store = JSON.parse(File.read(path))
            data = store[store_name] if store.is_a?(Hash)
          rescue StandardError
            data = nil
          end
        end
        # 兼容 1.46 之前写进模型属性的存档
        if data.nil?
          legacy = (m.get_attribute('dsh_camera', store_name) rescue nil)
          data = JSON.parse(legacy) if legacy.is_a?(String)
        end
        raise Error.new('not_found', "camera '#{store_name}' 未保存") unless data
        target = mm_point(data['target_mm'])
        eye = mm_point(data['eye_mm'])
        up = vec_from(data['up'], Geom::Vector3d.new(0, 0, 1))
        cam = Sketchup::Camera.new(eye, target, up)
        cam.fov = data['fov'].to_f if data['fov']
        cam.perspective = data['perspective'] != false
        if cam.perspective? == false && data['ortho_height_mm']
          cam.height = data['ortho_height_mm'].to_f / 25.4
        end
        v.camera = cam
        return { 'action' => 'restore', 'name' => store_name, 'camera' => camera_info(v.camera) }
      end

      if action == 'front'
        bb = m.bounds
        raise Error.new('empty_model', '模型为空，无法计算正面机位') unless bb.valid?
        c = bb.center
        dist = [bb.width, bb.height, bb.depth].max * 1.8
        eye = Geom::Point3d.new(c.x, bb.min.y - dist, c.z)
        target = Geom::Point3d.new(c.x, c.y, c.z)
        cam = Sketchup::Camera.new(eye, target, Geom::Vector3d.new(0, 0, 1))
        cam.fov = (args['fov'] || 55).to_f
        v.camera = cam
        return { 'action' => 'front', 'camera' => camera_info(v.camera) }
      end

      eye = mm_point(args['eye'])
      target = mm_point(args['target'])
      up = vec_from(args['up'], Geom::Vector3d.new(0, 0, 1))
      direction = target - eye
      if direction.length < 1e-9
        raise Error.new('bad_args', 'eye 和 target 不能重合')
      end
      if up.cross(direction).length < 1e-9
        up = Geom::Vector3d.new(0, 0, 1)
        up = Geom::Vector3d.new(0, 1, 0) if up.cross(direction).length < 1e-9
      end
      cam = Sketchup::Camera.new(eye, target, up)
      cam.fov = (args['fov'] || 55).to_f
      cam.perspective = args['perspective'] != false
      v.camera = cam
      { 'action' => 'set', 'camera' => camera_info(v.camera) }
    end

    # 截图。args: viewport, width, height, camera(哈希: eye/target/up/perspective), ortho, name, restore
    ACTIONS['shot'] = lambda do |_srv, args|
      m = model
      v = m.active_view
      w = (args['width'] || 1280).to_i
      h = (args['height'] || 800).to_i
      vp = args.key?('viewport') ? (args['viewport'] ? true : false) : false
      restore = args.key?('restore') ? (args['restore'] ? true : false) : true

      # 渲染模式（可选）。实测这台 SketchUp 2026：
      #   RenderMode 0 = 线框 / 1 = 单色（**不显示材质颜色**）/ 2 = 着色+贴图（默认，能看材质）
      # 所以想验证材质必须用 2。要"材质本色不带光照"目前没有可用的模式——
      # 1 是单色，会把所有材质画成同一种灰。
      ro = m.rendering_options
      saved_render_mode = nil
      if args['render_mode']
        begin
          saved_render_mode = ro['RenderMode']
          ro['RenderMode'] = args['render_mode'].to_i
        rescue StandardError
          saved_render_mode = nil
        end
      end

      require 'fileutils'
      if args['path'] && !args['path'].to_s.strip.empty?
        path = File.expand_path(args['path'].to_s.tr('\\', '/'))
        name = File.basename(path, '.*')
      else
        name = (args['name'] || "shot-#{Time.now.strftime('%H%M%S')}").to_s.gsub(/[^0-9A-Za-z_\-]/, '_')
        path = "#{Paths.shots}/#{name}.png"
      end
      if !inside_workspace?(path) && !allow_outside?(args)
        raise Error.new('outside_workspace', "拒绝写入工作区之外的路径: #{path}")
      end
      FileUtils.mkdir_p(File.dirname(path))
      # mkdir 之后再确认一次：防止检查后父目录被替换成指向外部的链接。
      if !inside_workspace?(path) && !allow_outside?(args)
        raise Error.new('outside_workspace', "拒绝写入工作区之外的路径: #{path}")
      end

      # 记住状态，拍完恢复（否则我的取景会污染你的工作视图）
      cam = v.camera
      saved = {
        eye: cam.eye.to_a, target: cam.target.to_a, up: cam.up.to_a,
        perspective: cam.perspective?, fov: cam.fov, height: cam.height
      }

      begin
        if (c = args['camera']) && c.is_a?(Hash)
          eye    = c['eye']
          target = c['target']
          if eye && target
            newcam = Sketchup::Camera.new(
              Geom::Point3d.new(eye[0].to_f / 25.4, eye[1].to_f / 25.4, eye[2].to_f / 25.4),
              Geom::Point3d.new(target[0].to_f / 25.4, target[1].to_f / 25.4, target[2].to_f / 25.4),
              Geom::Vector3d.new(*((c['up'] || [0, 0, 1]).map(&:to_f)))
            )
            newcam.perspective = c['perspective'] ? true : false if c.key?('perspective')
            newcam.fov = c['fov'].to_f if c['fov']
            m.active_view.camera = newcam
          end
        end

        v.zoom_extents if args['zoom']
        res = { path: path, width: w, height: h, viewport: vp }
        opts = { filename: path, width: w, height: h, antialias: true, compression: 0.9 }
        wrote = nil
        begin
          wrote = vp ? v.write_image(opts) : v.write_image(opts)
        rescue ArgumentError => e
          res[:write_image_warning] = e.message
        rescue StandardError => e
          res[:write_image_warning] = "#{e.class}: #{e.message}"
        end
        res[:write_returned] = wrote.inspect unless wrote.nil?

        unless File.exist?(path)
          alt = "#{File.dirname(path)}/#{name}.jpg"
          begin
            v.write_image(opts.merge(filename: alt, format: 'jpg'))
          rescue StandardError
            nil
          end
          if File.exist?(alt)
            path = alt
            res[:path] = alt
          else
            raise Error.new('shot_failed',
                                       "截图没有生成：#{(res[:write_image_warning] || '未报错但文件不存在').to_s[0, 300]}")
          end
        end

        res[:bytes] = File.size(path)
        res[:mtime] = File.mtime(path).strftime('%H:%M:%S')
        res[:camera_used_mm] = {
          eye: m.active_view.camera.eye.to_a.map { |x| to_mm(x) },
          target: m.active_view.camera.target.to_a.map { |x| to_mm(x) }
        }
        res
      ensure
        if restore
          begin
            newcam = Sketchup::Camera.new(
              Geom::Point3d.new(*saved[:eye]),
              Geom::Point3d.new(*saved[:target]),
              Geom::Vector3d.new(*saved[:up])
            )
            newcam.perspective = saved[:perspective]
            saved[:perspective] ? (newcam.fov = saved[:fov]) : (newcam.height = saved[:height])
            m.active_view.camera = newcam
          rescue StandardError
            nil
          end
        end
        # 渲染模式也要恢复，否则我截图会改掉你视图的显示方式
        if saved_render_mode
          begin
            ro['RenderMode'] = saved_render_mode
          rescue StandardError
            nil
          end
        end
      end
    end

    # 存盘。args: path（默认落在 DSH 工作区）, overwrite
    ACTIONS['save'] = lambda do |_srv, args|
      m = model
      path = args['path']
      if path.nil? || path.to_s.empty?
        require 'fileutils'
        FileUtils.mkdir_p("#{Paths.workspace}/models")
        stamp = Time.now.strftime('%Y%m%d-%H%M%S')
        path = "#{Paths.workspace}/models/model-#{stamp}.skp"
      end
      path = File.expand_path(path.to_s.tr('\\', '/'))
      # ⚠️ 这里原来写的是硬编码的工作区目录名 —— **写死了工作区名**。
      # 换机器（或改目录名）之后，连正常保存都会被拒：
      # 症状是 save/export 一律报 outside_workspace，而原因看不出来。
      if !inside_workspace?(path) && !allow_outside?(args)
        raise Error.new('outside_workspace',
                                   "拒绝写入工作区之外的路径: #{path}（确实要写请传 allow_outside: true）")
      end
      if File.exist?(path) && !args['overwrite']
        raise Error.new('exists', "文件已存在: #{path}（要覆盖请传 overwrite: true）")
      end
      require 'fileutils'
      FileUtils.mkdir_p(File.dirname(path))
      # mkdir 之后再确认一次：防止检查后父目录被替换成指向外部的链接。
      if !inside_workspace?(path) && !allow_outside?(args)
        raise Error.new('outside_workspace', "拒绝写入工作区之外的路径: #{path}")
      end
      ok = m.save(path)
      size = File.exist?(path) ? File.size(path) : 0
      actual = (m.path.to_s.tr('\\', '/') rescue '')
      if !ok || size <= 0
        raise Error.new('save_failed',
                        "save 返回 #{ok.inspect}，但文件为 #{size} 字节：#{path}")
      end
      unless actual.empty? || File.expand_path(actual) == path
        raise Error.new('save_path_mismatch',
                        "保存后模型实际路径是 #{actual}，不是请求的 #{path}")
      end
      { saved: true, path: path, bytes: size, title: m.title }
    end

    ACTIONS['undo'] = lambda do |_srv, args|
      m = model
      n = [(args['count'] || 1).to_i, 20].min
      # 注意：撤销在 **Sketchup 模块**上（Sketchup.undo），不在 Model 上。
      # Model 上只有 start_operation / commit_operation / abort_operation；
      # 实测 m.undo 报 `undefined method 'undo' for Sketchup::Model`。
      unless Sketchup.respond_to?(:undo)
        raise Error.new('undo_unsupported', '本 SketchUp 版本不提供 Sketchup.undo')
      end
      # 而且 **Sketchup.undo 成功时返回 nil**，不能拿返回值当成功判据——
      # 我第一版写 `break unless ok`，于是"撤销成功却报告 undone=0"。
      # 正确的判据是：模型计数有没有真的变。
      delta = {}
      done = 0
      n.times do
        before = snapshot(m)
        begin
          Sketchup.undo
        rescue StandardError => e
          raise Error.new('undo_failed', "#{e.class}: #{e.message}")
        end
        d = diff_of(before, snapshot(m))
        break if d.empty?
        done += 1
        delta = d
      end
      { undone: done, requested: n, delta: delta, counts_after: snapshot(m),
        api: 'Sketchup.undo（成功返回 nil，判据用计数变化）' }
    end

    ACTIONS['redo'] = lambda do |_srv, args|
      m = model
      n = [(args['count'] || 1).to_i, 20].min
      unless Sketchup.respond_to?(:redo)
        raise Error.new('redo_unsupported', '本 SketchUp 版本不提供 Sketchup.redo')
      end
      delta = {}
      done = 0
      n.times do
        before = snapshot(m)
        begin
          Sketchup.redo
        rescue StandardError => e
          raise Error.new('redo_failed', "#{e.class}: #{e.message}")
        end
        d = diff_of(before, snapshot(m))
        break if d.empty?
        done += 1
        delta = d
      end
      { redone: done, requested: n, delta: delta }
    end

    # 说明"我能看到什么、看不到什么"。
    # 实测结论（别凭记忆改）：
    #   Sketchup::Model 上**没有** undo / redo / undo_stack_length / active_operations
    #   撤销与重做在 **Sketchup 模块**上：Sketchup.undo / Sketchup.redo
    #   所以"撤销栈里有哪些操作名"拿不到——如实说明，而不是返回空数组假装正常。
    ACTIONS['history'] = lambda do |_srv, _args|
      m = model
      probe = {
        'Model#undo' => m.respond_to?(:undo),
        'Model#redo' => m.respond_to?(:redo),
        'Model#undo_stack_length' => m.respond_to?(:undo_stack_length),
        'Model#active_operations' => m.respond_to?(:active_operations),
        'Model#start_operation' => m.respond_to?(:start_operation),
        'Sketchup.undo' => Sketchup.respond_to?(:undo),
        'Sketchup.redo' => Sketchup.respond_to?(:redo)
      }
      {
        available_methods: probe,
        counts: snapshot(m),
        model_modified: m.modified?,
        note: '撤销/重做在 Sketchup 模块上（Sketchup.undo / Sketchup.redo），Model 上没有。' \
              '本版不提供"列出撤销栈操作名"的能力，因此无法预演你会看到什么——' \
              '但 DSH 的每个操作都包成一个命名操作（op_name），会出现在你的撤销菜单里。'
      }
    end

    # 选中指定 entityID（让我能"指"给你看，也能把选择集当工作集）
    ACTIONS['select'] = lambda do |_srv, args|
      m = model
      ids = args['ids']
      ids = [ids] if ids.is_a?(Integer)
      ids = [] unless ids.is_a?(Array)
      m.selection.clear
      found = []
      missing = []
      ids.each do |id|
        e = m.find_entity_by_id(id.to_i)
        if e
          m.selection.add(e)
          found << id
        else
          missing << id
        end
      end
      { selected: found, missing: missing, count: m.selection.length }
    end

    # 量两个点之间的距离（毫米），用来核对我看图估出来的尺寸
    ACTIONS['measure'] = lambda do |_srv, args|
      a = args['from']
      b = args['to']
      raise Error.new('bad_args', '需要 from 和 to，各为 [x,y,z] 毫米') unless a && b
      pa = Geom::Point3d.new(a[0].to_f / 25.4, a[1].to_f / 25.4, a[2].to_f / 25.4)
      pb = Geom::Point3d.new(b[0].to_f / 25.4, b[1].to_f / 25.4, b[2].to_f / 25.4)
      v = pa.vector_to(pb)
      {
        distance_mm: to_mm(v.length),
        delta_mm: v.to_a.map { |x| to_mm(x) },
        from_mm: a, to_mm: b
      }
    end

    # 删除顶层实体。args: ids 或 all=true（all 需要 confirm）
    ACTIONS['erase'] = lambda do |_srv, args|
      m = model
      before = snapshot(m)
      if args['all']
        unless args['confirm']
          raise Error.new('need_confirm', '要清空模型请传 confirm: true')
        end
        n = m.entities.length
        m.start_operation('DSH 清空', true)
        m.entities.clear!
        m.commit_operation
        return { erased: n, scope: 'all', delta: diff_of(before, snapshot(m)) }
      end
      ids = args['ids']
      ids = [ids] if ids.is_a?(Integer)
      ids = [] unless ids.is_a?(Array)
      raise Error.new('bad_args', '需要 ids 数组，或 all: true + confirm: true') if ids.empty?
      m.start_operation('DSH 删除', true)
      n = 0
      gone = []
      ids.each do |id|
        e = m.find_entity_by_id(id.to_i)
        next unless e
        e.erase!
        n += 1
        gone << id
      end
      m.commit_operation
      { erased: n, ids: gone, delta: diff_of(before, snapshot(m)) }
    end

    # 把相机对准某个实体或整个模型——比盲猜坐标可靠得多
    # args: id / ids / zoom_all, margin
    ACTIONS['focus'] = lambda do |_srv, args|
      m = model
      v = m.active_view
      if args['id'] || args['ids']
        ids = args['ids'] || [args['id']]
        ids = [ids] if ids.is_a?(Integer)
        ents = ids.map { |i| m.find_entity_by_id(i.to_i) }.compact
        raise Error.new('not_found', '没有一个 id 找得到') if ents.empty?
        bb = Geom::BoundingBox.new
        ents.each { |e| bb.add(e.bounds) }
        v.zoom(bb)
        { focused: ents.map { |e| safe_name(e) }, bbox_mm: bbox_info(bb) }
      else
        v.zoom_extents
        { focused: 'all', bbox_mm: bbox_info(m.bounds) }
      end
    end

    # 从磁盘导入模型/组件（.skp / .dae / .obj 等），落在工作区内
    ACTIONS['import'] = lambda do |_srv, args|
      m = model
      raw = args['path'].to_s
      raise Error.new('bad_args', '需要 path') if raw.strip.empty?
      path = File.expand_path(raw.tr('\\', '/'))
      if !inside_workspace?(path) && !allow_outside?(args)
        raise Error.new('outside_workspace', "拒绝读取工作区之外的文件: #{path}")
      end
      raise Error.new('not_found', "文件不存在: #{path}") unless File.exist?(path)
      ok = m.import(path)
      { imported: ok ? true : false, path: path, entities_after: m.entities.length,
        new_top_level: m.entities.to_a.last(5).map { |e| entity_row(e) } }
    end

    # 导出：让我或你能拿到别的格式
    ACTIONS['export'] = lambda do |_srv, args|
      m = model
      raw = args['path'].to_s
      raise Error.new('bad_args', '需要 path（含扩展名，如 .dae/.obj/.stl）') if raw.strip.empty?
      path = File.expand_path(raw.tr('\\', '/'))
      if !inside_workspace?(path) && !allow_outside?(args)
        raise Error.new('outside_workspace', "拒绝写入工作区之外: #{path}")
      end
      require 'fileutils'
      FileUtils.mkdir_p(File.dirname(path))
      # mkdir 之后再确认一次：防止检查后父目录被替换成指向外部的链接。
      if !inside_workspace?(path) && !allow_outside?(args)
        raise Error.new('outside_workspace', "拒绝写入工作区之外: #{path}")
      end
      ok = m.export(path)
      { exported: ok ? true : false, path: path, bytes: (File.exist?(path) ? File.size(path) : nil) }
    end

    ACTIONS['help'] = lambda do |_srv, _args|
      {
        actions: ACTIONS.keys.sort,
        notes: {
          eval: 'args: code(String|Array), undo(bool,默认true), op_name, preview(bool 干跑), print(bool)',
          shot: 'args: width,height,camera{eye,target,up,perspective,fov}(毫米),name,restore',
          info: 'args: scope(top|all|faces|edges|selection), limit, depth',
          save: 'args: path(默认落工作区), overwrite',
          erase: 'args: ids[] 或 all:true+confirm:true',
          export: 'args: path, allow_outside',
          focus: 'args: id / ids[] / 空=zoom_extents',
          measure: 'args: from[x,y,z] to[x,y,z] 毫米'
        },
        units: '所有坐标/尺寸对外一律毫米'
      }
    end
  end
end
end
