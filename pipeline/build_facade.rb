# build_facade.rb —— 立面/门头参数化建模（毫米，X 宽 / Y 深 / Z 高）
#
# 为什么要单独一层：平面管线的 build_from_plan.rb 是"墙/楼板/房间"语义，
# 而立面（舞台门头、店招、幕墙）是"体块 + 开口 + 构件"语义，两者不通用。
#
# 数据契约见 pipeline/facade_schema.md。所有长度都是毫米；Z 从地面起算。
# 全部几何都按组件分组（一个体块一个组），方便材质、隐藏、点选和后续 union。
module DSH
  module SuStudio
    module FacadeBuild
      module_function

      def mm(v)
        v.to_f / 25.4
      end

      def bounds_mm(entity)
        bb = entity.bounds
        {
          'min' => [bb.min.x, bb.min.y, bb.min.z].map { |v| (v * 25.4).round(1) },
          'size' => [(bb.width * 25.4).round(1), (bb.height * 25.4).round(1), (bb.depth * 25.4).round(1)]
        }
      end

      # 轴对齐盒子。坐标全部毫米；返回 Group。
      def box(ents, spec, name)
        x0 = spec['x0'].to_f
        y0 = spec['y0'].to_f
        z0 = spec['z0'].to_f
        x1 = spec['x1'].to_f
        y1 = spec['y1'].to_f
        z1 = spec['z1'].to_f
        if x1 <= x0 || y1 <= y0 || z1 <= z0
          raise "#{name}: 尺寸退化 (#{x0},#{y0},#{z0})-(#{x1},#{y1},#{z1})；检查 x0<x1 等"
        end
        pts = [
          Geom::Point3d.new(mm(x0), mm(y0), mm(z0)),
          Geom::Point3d.new(mm(x1), mm(y0), mm(z0)),
          Geom::Point3d.new(mm(x1), mm(y1), mm(z0)),
          Geom::Point3d.new(mm(x0), mm(y1), mm(z0))
        ]
        face = ents.add_face(pts)
        raise "#{name}: 无法成面（共面或退化）" if face.nil?
        g = ents.add_group(face)
        height = z1 - z0
        face.pushpull(face.normal.z >= 0 ? mm(height) : -mm(height))
        g.name = name
        g
      end

      # 可选材质：spec["material"] = {"name": "...", "rgb": "RRGGBB"}
      def material_for(model, spec)
        m = spec['material']
        return nil unless m.is_a?(Hash)
        name = (m['name'] || 'FD-MAT').to_s
        mat = model.materials[name] || model.materials.add(name)
        rgb = (m['rgb'] || 'CCCCCC').to_s.delete('#')
        begin
          mat.color = Sketchup::Color.new(rgb[0, 2].to_i(16), rgb[2, 2].to_i(16), rgb[4, 2].to_i(16))
        rescue StandardError
          nil
        end
        tex = m['texture'].to_s
        if !tex.empty? && File.file?(tex)
          begin
            mat.texture = tex
            # 贴图默认按图片 DPI 平铺（10m 的屏会铺出几十条），
            # 用 texture_size（毫米）把一张图铺满目标面。
            size = m['texture_size']
            if size.is_a?(Array) && size.length == 2
              mat.texture.size = [mm(size[0]), mm(size[1])]
            end
          rescue StandardError
            nil
          end
        end
        mat
      end

      # 弧形排布（用于门头两角的卷草/圆角过渡）：在 XZ 平面沿圆弧摆一组小盒。
      def arc_row(ents, spec, model)
        cx = spec['cx'].to_f
        cz = spec['cz'].to_f
        r = spec['r'].to_f
        a0 = (spec['from'] || 0).to_f
        a1 = (spec['to'] || 90).to_f
        count = [(spec['count'] || 8).to_i, 1].max
        w = (spec['w'] || 200).to_f
        d = (spec['d'] || 300).to_f
        y = (spec['y'] || 0).to_f
        name = spec['name'] || '弧段'
        mat = material_for(model, spec)
        count.times.map do |i|
          a = (a0 + (a1 - a0) * (i + 0.5) / count) * Math::PI / 180.0
          x = cx + r * Math.cos(a)
          z = cz + r * Math.sin(a)
          g = box(ents, {
                    'x0' => x - w / 2.0, 'x1' => x + w / 2.0,
                    'y0' => y, 'y1' => y + d,
                    'z0' => z - w / 2.0, 'z1' => z + w / 2.0
                  }, "#{name}-#{i + 1}")
          g.material = mat if mat
          { 'kind' => 'arc', 'name' => g.name, 'ok' => true }
        end
      end

      # 剖面：在指定轴上放一个 SectionPlane（渲染/截图前生效）。
      # axis: x / y / z；at 是毫米坐标。
      def section_plane(ents, spec)
        axis = (spec['axis'] || 'y').to_s
        at = spec['at'].to_f
        pt, vec = case axis
                  when 'x' then [Geom::Point3d.new(mm(at), 0, 0), Geom::Vector3d.new(1, 0, 0)]
                  when 'y' then [Geom::Point3d.new(0, mm(at), 0), Geom::Vector3d.new(0, 1, 0)]
                  when 'z' then [Geom::Point3d.new(0, 0, mm(at)), Geom::Vector3d.new(0, 0, 1)]
                  else raise "section: 未知 axis #{axis.inspect}（x/y/z）"
                  end
        plane = ents.add_section_plane([pt, vec])
        plane.name = spec['name'] if plane && spec['name']
        { 'kind' => 'section', 'name' => (plane ? plane.name : spec['name']), 'ok' => !plane.nil? }
      end

      # 带矩形洞口的墙板：**不用布尔运算**，把板拆成"洞口边线切出来的格子"，
      # 只保留不在洞里的格子。门/窗洞因此是真的空，不是贴片。
      #
      # 为什么不用 subtract：upstream 实测 subtract 的体积对不上任何合理值，
      # 且会消耗传入的组；拆格子是纯加法，可靠、可预期。
      def panel(ents, spec, model)
        plane = (spec['plane'] || 'xz').to_s
        name = spec['name'] || '墙板'
        # 统一成 (u, v) 平面坐标 + t 厚度：
        #   xz：u=x, v=z, t=y   （正立面）
        #   yz：u=y, v=z, t=x   （侧立面）
        #   xy：u=x, v=y, t=z   （水平板）
        case plane
        when 'xz'
          u0, u1 = spec['x0'].to_f, spec['x1'].to_f
          v0, v1 = spec['z0'].to_f, spec['z1'].to_f
          t0, t1 = spec['y0'].to_f, spec['y1'].to_f
          key_u, key_v = %w[x z]
        when 'yz'
          u0, u1 = spec['y0'].to_f, spec['y1'].to_f
          v0, v1 = spec['z0'].to_f, spec['z1'].to_f
          t0, t1 = spec['x0'].to_f, spec['x1'].to_f
          key_u, key_v = %w[y z]
        when 'xy'
          u0, u1 = spec['x0'].to_f, spec['x1'].to_f
          v0, v1 = spec['y0'].to_f, spec['y1'].to_f
          t0, t1 = spec['z0'].to_f, spec['z1'].to_f
          key_u, key_v = %w[x y]
        else
          raise "#{name}: plane 必须是 xz / yz / xy"
        end

        holes = Array(spec['openings']).map do |h|
          a = h["#{key_u}0"].to_f
          b = h["#{key_u}1"].to_f
          c = h["#{key_v}0"].to_f
          d = h["#{key_v}1"].to_f
          [a, b, c, d]
        end
        holes.each do |h|
          raise "#{name}: 洞口超出板范围" if h[0] < u0 - 0.5 || h[1] > u1 + 0.5 ||
                                            h[2] < v0 - 0.5 || h[3] > v1 + 0.5
        end
        us = ([u0, u1] + holes.flat_map { |h| [h[0], h[1]] }).uniq.sort
        vs = ([v0, v1] + holes.flat_map { |h| [h[2], h[3]] }).uniq.sort
        mat = material_for(model, spec)
        rows = []
        (0...(us.length - 1)).each do |i|
          (0...(vs.length - 1)).each do |j|
            cu0 = us[i]
            cu1 = us[i + 1]
            cv0 = vs[j]
            cv1 = vs[j + 1]
            next if cu1 <= cu0 + 0.5 || cv1 <= cv0 + 0.5
            cum = (cu0 + cu1) / 2.0
            cvm = (cv0 + cv1) / 2.0
            next if holes.any? { |h| cum > h[0] && cum < h[1] && cvm > h[2] && cvm < h[3] }
            box_spec = case plane
                       when 'xz'
                         { 'x0' => cu0, 'x1' => cu1, 'y0' => t0, 'y1' => t1,
                           'z0' => cv0, 'z1' => cv1 }
                       when 'yz'
                         { 'x0' => t0, 'x1' => t1, 'y0' => cu0, 'y1' => cu1,
                           'z0' => cv0, 'z1' => cv1 }
                       else
                         { 'x0' => cu0, 'x1' => cu1, 'y0' => cv0, 'y1' => cv1,
                           'z0' => t0, 'z1' => t1 }
                       end
            g = box(ents, box_spec, format('%s-%d-%d', name, i + 1, j + 1))
            g.material = mat if mat
            rows << { 'kind' => 'panel_cell', 'name' => g.name, 'ok' => true }
          end
        end
        rows
      end

      # 任意多边形（XZ 平面）沿 Y 挤出：做圆弧、卷草、异形装饰用。
      def profile_extrude(ents, spec, model, name)
        pts2 = spec['points']
        raise "#{name}: points 至少 3 个点" unless pts2.is_a?(Array) && pts2.size >= 3
        y0 = spec['y0'].to_f
        y1 = spec['y1'].to_f
        raise "#{name}: y1 必须大于 y0" if y1 <= y0
        pts = pts2.map { |x, z| Geom::Point3d.new(mm(x.to_f), mm(y0), mm(z.to_f)) }
        face = ents.add_face(pts)
        raise "#{name}: 无法成面（点共线或自交）" if face.nil?
        g = ents.add_group(face)
        face.pushpull(face.normal.y >= 0 ? mm(y1 - y0) : -mm(y1 - y0))
        g.name = name
        mat = material_for(model, spec)
        g.material = mat if mat
        g
      end

      # 涡卷（卷草）：阿基米德螺线带，沿 Y 挤出。用来做门头两角的卷草。
      def volute(ents, spec, model)
        cx = spec['cx'].to_f
        cz = spec['cz'].to_f
        r0 = spec['r0'].to_f
        r1 = spec['r1'].to_f
        turns = (spec['turns'] || 1.25).to_f
        segs = [(spec['segments'] || 40).to_i, 8].max
        w = (spec['w'] || 220).to_f
        dir = (spec['dir'] || 1).to_i >= 0 ? 1 : -1
        name = spec['name'] || '涡卷'
        raise "#{name}: r1 必须大于 r0" if r1 <= r0
        raise "#{name}: w 必须小于 2*r0" if w >= 2 * r0
        outer = []
        inner = []
        (0..segs).each do |i|
          t = i.to_f / segs
          th = t * turns * 2 * Math::PI
          r = r0 + (r1 - r0) * t
          outer << [cx + dir * (r + w / 2.0) * Math.cos(th), cz + (r + w / 2.0) * Math.sin(th)]
          inner << [cx + dir * (r - w / 2.0) * Math.cos(th), cz + (r - w / 2.0) * Math.sin(th)]
        end
        pts = outer + inner.reverse
        g = profile_extrude(ents, { 'points' => pts, 'y0' => spec['y0'].to_f,
                                    'y1' => spec['y1'].to_f, 'material' => spec['material'] },
                            model, name)
        { 'kind' => 'volute', 'name' => g.name, 'ok' => true,
          'size_mm' => bounds_mm(g)['size'] }
      end

      # 圆管桁架辅助：在同一个 group 里沿两点连线扫一个圆管。
      def tube_along(ge, p1, p2, radius, segs = 12)
        path = ge.add_edges(p1, p2)
        dir = p2 - p1
        prof = ge.add_circle(p1, dir.normalize, radius, segs)
        face = ge.add_face(prof)
        raise 'tube profile failed' if face.nil?
        face.followme(path)
      end

      def ring_tube_into(ge, cx, cy, z, r, tr, segs)
        path = ge.add_circle([mm(cx), mm(cy), mm(z)], [0, 0, 1], mm(r), segs)
        prof = ge.add_circle([mm(cx + r), mm(cy), mm(z)], [0, 1, 0], mm(tr), 12)
        face = ge.add_face(prof)
        raise 'ring chord profile failed' if face.nil?
        face.followme(path)
      end

      def arc_tube_into(ge, cx, cz, r, a0, a1, y, tr, segs)
        pts = (0..segs).map do |i|
          a = (a0 + (a1 - a0) * i / segs.to_f) * Math::PI / 180.0
          Geom::Point3d.new(mm(cx + r * Math.cos(a)), mm(y), mm(cz + r * Math.sin(a)))
        end
        path = ge.add_curve(pts)
        a_start = a0 * Math::PI / 180.0
        tangent = Geom::Vector3d.new(-Math.sin(a_start), 0, Math.cos(a_start))
        prof = ge.add_circle(pts.first, tangent, mm(tr), 12)
        face = ge.add_face(prof)
        raise 'arc chord profile failed' if face.nil?
        face.followme(path)
      end

      # 圆管桁架弧：内外两道圆管弦 + N 根径向圆管。
      def arc_truss(ents, spec, model)
        cx = spec['cx'].to_f
        cz = spec['cz'].to_f
        r = spec['r'].to_f
        w = (spec['w'] || 300).to_f
        tr = (spec['tube_r'] || 50).to_f
        a0 = (spec['a0'] || 0).to_f
        a1 = (spec['a1'] || 180).to_f
        y = spec['y'].to_f
        segs = [(spec['segments'] || 32).to_i, 8].max
        n = [(spec['connectors'] || 12).to_i, 3].max
        r_in = r - w / 2.0
        r_out = r + w / 2.0
        raise "#{spec['name']}: r 必须大于 w/2 + tube_r" if r_in <= tr
        g = ents.add_group
        ge = g.entities
        arc_tube_into(ge, cx, cz, r_in, a0, a1, y, tr, segs)
        arc_tube_into(ge, cx, cz, r_out, a0, a1, y, tr, segs)
        if (spec['web'] || 'radial').to_s == 'zigzag'
          (0...(n - 1)).each do |i|
            a_0 = (a0 + (a1 - a0) * i / (n - 1.0)) * Math::PI / 180.0
            a_1 = (a0 + (a1 - a0) * (i + 1) / (n - 1.0)) * Math::PI / 180.0
            pi0 = Geom::Point3d.new(mm(cx + r_in * Math.cos(a_0)), mm(y), mm(cz + r_in * Math.sin(a_0)))
            po0 = Geom::Point3d.new(mm(cx + r_out * Math.cos(a_0)), mm(y), mm(cz + r_out * Math.sin(a_0)))
            pi1 = Geom::Point3d.new(mm(cx + r_in * Math.cos(a_1)), mm(y), mm(cz + r_in * Math.sin(a_1)))
            po1 = Geom::Point3d.new(mm(cx + r_out * Math.cos(a_1)), mm(y), mm(cz + r_out * Math.sin(a_1)))
            tube_along(ge, pi0, po1, mm(tr), 12)
            tube_along(ge, po0, pi1, mm(tr), 12)
          end
        else
          n.times do |i|
            a = (a0 + (a1 - a0) * i / (n - 1.0)) * Math::PI / 180.0
            p1 = Geom::Point3d.new(mm(cx + r_in * Math.cos(a)), mm(y), mm(cz + r_in * Math.sin(a)))
            p2 = Geom::Point3d.new(mm(cx + r_out * Math.cos(a)), mm(y), mm(cz + r_out * Math.sin(a)))
            tube_along(ge, p1, p2, mm(tr), 12)
          end
        end
        g.name = spec['name'] || '圆管桁架弧'
        mat = material_for(model, spec)
        g.material = mat if mat
        { 'kind' => 'arc_truss', 'name' => g.name, 'ok' => true,
          'size_mm' => bounds_mm(g)['size'] }
      end

      # 圆管桁架环：内外两道圆管弦 + N 根径向圆管，形成真正的环形桁架。
      def ring_truss(ents, spec, model)
        cx = spec['cx'].to_f
        cy = spec['cy'].to_f
        z = spec['z'].to_f
        r = spec['r'].to_f
        w = (spec['w'] || 300).to_f
        tr = (spec['tube_r'] || 60).to_f
        segs = [(spec['segments'] || 48).to_i, 12].max
        n = [(spec['connectors'] || 12).to_i, 3].max
        r_in = r - w / 2.0
        r_out = r + w / 2.0
        raise "#{spec['name']}: r 必须大于 w/2 + tube_r" if r_in <= tr
        g = ents.add_group
        ge = g.entities
        ring_tube_into(ge, cx, cy, z, r_in, tr, segs)
        ring_tube_into(ge, cx, cy, z, r_out, tr, segs)
        if (spec['web'] || 'radial').to_s == 'zigzag'
          n.times do |i|
            a0 = 2 * Math::PI * i / n
            a1 = 2 * Math::PI * (i + 1) / n
            pi0 = Geom::Point3d.new(mm(cx + r_in * Math.cos(a0)), mm(cy + r_in * Math.sin(a0)), mm(z))
            po0 = Geom::Point3d.new(mm(cx + r_out * Math.cos(a0)), mm(cy + r_out * Math.sin(a0)), mm(z))
            pi1 = Geom::Point3d.new(mm(cx + r_in * Math.cos(a1)), mm(cy + r_in * Math.sin(a1)), mm(z))
            po1 = Geom::Point3d.new(mm(cx + r_out * Math.cos(a1)), mm(cy + r_out * Math.sin(a1)), mm(z))
            tube_along(ge, pi0, po1, mm(tr), 12)
            tube_along(ge, po0, pi1, mm(tr), 12)
          end
        else
          n.times do |i|
            a = 2 * Math::PI * i / n
            p1 = Geom::Point3d.new(mm(cx + r_in * Math.cos(a)), mm(cy + r_in * Math.sin(a)), mm(z))
            p2 = Geom::Point3d.new(mm(cx + r_out * Math.cos(a)), mm(cy + r_out * Math.sin(a)), mm(z))
            tube_along(ge, p1, p2, mm(tr), 12)
          end
        end
        g.name = spec['name'] || '圆管桁架环'
        mat = material_for(model, spec)
        g.material = mat if mat
        { 'kind' => 'ring_truss', 'name' => g.name, 'ok' => true,
          'size_mm' => bounds_mm(g)['size'] }
      end

      # 水平圆管环（真圆管）：轮廓圆沿水平圆路径 followme。
      def ring_tube(ents, spec, model)
        cx = spec['cx'].to_f
        cy = spec['cy'].to_f
        z = spec['z'].to_f
        r = spec['r'].to_f
        tr = (spec['tube_r'] || 80).to_f
        segs = [(spec['segments'] || 48).to_i, 8].max
        raise "#{spec['name']}: r 必须大于 tube_r" if r <= tr
        g = ents.add_group
        ge = g.entities
        path = ge.add_circle([mm(cx), mm(cy), mm(z)], [0, 0, 1], mm(r), segs)
        prof = ge.add_circle([mm(cx + r), mm(cy), mm(z)], [0, 1, 0], mm(tr), 12)
        face = ge.add_face(prof)
        raise "#{spec['name']}: 轮廓圆无法成面" if face.nil?
        face.followme(path)
        g.name = spec['name'] || '圆管环'
        mat = material_for(model, spec)
        g.material = mat if mat
        { 'kind' => 'ring_tube', 'name' => g.name, 'ok' => true,
          'size_mm' => bounds_mm(g)['size'] }
      end

      # 圆管弧（真圆管）：轮廓圆沿 XZ 平面圆弧路径 followme。
      def arc_tube(ents, spec, model)
        cx = spec['cx'].to_f
        cz = spec['cz'].to_f
        r = spec['r'].to_f
        tr = (spec['tube_r'] || 70).to_f
        a0 = (spec['a0'] || 0).to_f
        a1 = (spec['a1'] || 180).to_f
        y = spec['y'].to_f
        segs = [(spec['segments'] || 32).to_i, 8].max
        raise "#{spec['name']}: r 必须大于 tube_r" if r <= tr
        g = ents.add_group
        ge = g.entities
        pts = (0..segs).map do |i|
          a = (a0 + (a1 - a0) * i / segs.to_f) * Math::PI / 180.0
          Geom::Point3d.new(mm(cx + r * Math.cos(a)), mm(y), mm(cz + r * Math.sin(a)))
        end
        path = ge.add_curve(pts)
        a_start = a0 * Math::PI / 180.0
        tangent = Geom::Vector3d.new(-Math.sin(a_start), 0, Math.cos(a_start))
        prof = ge.add_circle(pts.first, tangent, mm(tr), 12)
        face = ge.add_face(prof)
        raise "#{spec['name']}: 轮廓圆无法成面" if face.nil?
        face.followme(path)
        g.name = spec['name'] || '圆管弧'
        mat = material_for(model, spec)
        g.material = mat if mat
        { 'kind' => 'arc_tube', 'name' => g.name, 'ok' => true,
          'size_mm' => bounds_mm(g)['size'] }
      end

      # 水平圆环带（XY 平面）：圆形灯架/环梁，沿 Z 挤出。
      def ring_band(ents, spec, model)
        cx = spec['cx'].to_f
        cy = spec['cy'].to_f
        r = spec['r'].to_f
        w = (spec['w'] || 200).to_f
        z0 = spec['z0'].to_f
        z1 = spec['z1'].to_f
        segs = [(spec['segments'] || 48).to_i, 8].max
        raise "#{spec['name']}: r 必须大于 w/2" if r <= w / 2.0
        raise "#{spec['name']}: z1 必须大于 z0" if z1 <= z0
        outer = []
        inner = []
        (0...segs).each do |i|
          a = 2 * Math::PI * i / segs
          outer << [cx + (r + w / 2.0) * Math.cos(a), cy + (r + w / 2.0) * Math.sin(a)]
          inner << [cx + (r - w / 2.0) * Math.cos(a), cy + (r - w / 2.0) * Math.sin(a)]
        end
        pts = (outer + inner.reverse).map { |x, y| Geom::Point3d.new(mm(x), mm(y), mm(z0)) }
        face = ents.add_face(pts)
        raise "#{spec['name']}: 无法成面" if face.nil?
        g = ents.add_group(face)
        face.pushpull(mm(z1 - z0))
        g.name = spec['name'] || '环梁'
        mat = material_for(model, spec)
        g.material = mat if mat
        { 'kind' => 'ring_band', 'name' => g.name, 'ok' => true,
          'size_mm' => bounds_mm(g)['size'] }
      end

      # 弧形带：沿 XZ 平面的一段圆弧生成环带实体（弧形桁架/弧形景片）。
      def arc_band(ents, spec, model)
        cx = spec['cx'].to_f
        cz = spec['cz'].to_f
        r = spec['r'].to_f
        w = (spec['w'] || 140).to_f
        a0 = (spec['a0'] || 0).to_f
        a1 = (spec['a1'] || 180).to_f
        segs = [(spec['segments'] || 24).to_i, 4].max
        y0 = spec['y0'].to_f
        y1 = spec['y1'].to_f
        raise "#{spec['name']}: r 必须大于 w/2" if r <= w / 2.0
        outer = []
        inner = []
        (0..segs).each do |i|
          a = (a0 + (a1 - a0) * i / segs.to_f) * Math::PI / 180.0
          outer << [cx + (r + w / 2.0) * Math.cos(a), cz + (r + w / 2.0) * Math.sin(a)]
          inner << [cx + (r - w / 2.0) * Math.cos(a), cz + (r - w / 2.0) * Math.sin(a)]
        end
        g = profile_extrude(ents, { 'points' => outer + inner.reverse,
                                    'y0' => y0, 'y1' => y1,
                                    'material' => spec['material'] },
                            model, spec['name'] || '弧形')
        { 'kind' => 'arc_band', 'name' => g.name, 'ok' => true,
          'size_mm' => bounds_mm(g)['size'] }
      end

      # 门洞上角的四分之一圆角（实体角块，不是贴片）：
      # 用"角点 + 圆弧"围成的扇形多边形挤出，内角是圆的。
      def corner_fillet(ents, spec, model)
        cx = spec['cx'].to_f
        cz = spec['cz'].to_f
        r = spec['r'].to_f
        segs = [(spec['segments'] || 10).to_i, 2].max
        dir = (spec['dir'] || 'left_top').to_s
        pts = []
        if dir == 'left_top'
          pts << [cx, cz]                 # 角点
          pts << [cx + r, cz]             # 弧起点（上边）
          (1...segs).each do |i|           # 弧上的中间点（不含两端）
            a = (90.0 - 90.0 * i / segs) * Math::PI / 180.0
            pts << [cx + r + r * Math.cos(a), cz - r + r * Math.sin(a)]
          end
          pts << [cx, cz - r]             # 弧终点（左边）
        elsif dir == 'right_top'
          pts << [cx, cz]                 # 角点
          pts << [cx, cz - r]             # 弧起点（左边）
          (1...segs).each do |i|
            a = (0.0 + 90.0 * i / segs) * Math::PI / 180.0
            pts << [cx - r + r * Math.cos(a), cz - r + r * Math.sin(a)]
          end
          pts << [cx - r, cz]             # 弧终点（上边）
        else
          raise "corner_fillet: 未知 dir #{dir.inspect}（left_top/right_top）"
        end
        g = profile_extrude(ents, spec.merge('points' => pts), model, spec['name'] || '圆角')
        { 'kind' => 'corner_fillet', 'name' => g.name, 'ok' => true,
          'size_mm' => bounds_mm(g)['size'] }
      end

      # 桁架：上下弦 + 竖杆（轴对齐体块近似；斜撑留给 v2）。
      def truss_frame(ents, spec, model)
        x0 = spec['x0'].to_f
        x1 = spec['x1'].to_f
        y0 = spec['y0'].to_f
        y1 = spec['y1'].to_f
        z0 = spec['z0'].to_f
        z1 = spec['z1'].to_f
        bays = [(spec['bays'] || 8).to_i, 1].max
        chord = (spec['chord'] || 120).to_f
        name = spec['name'] || '桁架'
        mat = material_for(model, spec)
        rows = []
        add = lambda do |bx0, bx1, bz0, bz1, tag|
          g = box(ents, { 'x0' => bx0, 'x1' => bx1, 'y0' => y0, 'y1' => y1,
                          'z0' => bz0, 'z1' => bz1 }, "#{name}-#{tag}")
          g.material = mat if mat
          rows << { 'kind' => 'truss', 'name' => g.name, 'ok' => true }
        end
        add.call(x0, x1, z1 - chord, z1, '上弦')
        add.call(x0, x1, z0, z0 + chord, '下弦')
        step = (x1 - x0) / bays.to_f
        (bays + 1).times do |i|
          cx = x0 + step * i
          cx = [cx, x1 - chord].min
          add.call(cx, cx + chord, z0, z1, "竖杆#{i + 1}")
        end
        rows
      end

      def light_row(ents, spec)
        count = [(spec['count'] || 9).to_i, 1].max
        w = (spec['light_w'] || 200).to_f
        d = (spec['light_d'] || 200).to_f
        h = (spec['light_h'] || 300).to_f
        x0 = spec['x0'].to_f
        x1 = spec['x1'].to_f
        y = spec['y'].to_f
        z = spec['z'].to_f
        name = spec['name'] || '灯位'
        step = count > 1 ? (x1 - x0) / (count - 1).to_f : 0.0
        count.times.map do |i|
          cx = count > 1 ? x0 + step * i : (x0 + x1) / 2.0
          g = box(ents, {
                    'x0' => cx - w / 2.0, 'x1' => cx + w / 2.0,
                    'y0' => y - d / 2.0, 'y1' => y + d / 2.0,
                    'z0' => z, 'z1' => z + h
                  }, "#{name}-#{i + 1}")
          { 'kind' => 'light', 'name' => g.name, 'ok' => true }
        end
      end

      def build(data)
        model = Sketchup.active_model
        raise 'no active model' if model.nil?
        model.entities.clear! if data.fetch('clear', true)
        ents = model.entities

        parts = []
        Array(data['masses']).each do |spec|
          name = spec['name'] || spec['kind'] || 'mass'
          g = box(ents, spec, name)
          mat = material_for(model, spec)
          g.material = mat if mat
          parts << { 'kind' => spec['kind'] || 'mass', 'name' => name, 'ok' => true,
                     'size_mm' => bounds_mm(g)['size'] }
        end

        Array(data['fixtures']).each do |spec|
          case spec['kind']
          when 'light_row'
            light_row(ents, spec).each { |row| parts << row }
          when 'arc_row'
            arc_row(ents, spec, model).each { |row| parts << row }
          when 'truss_frame'
            truss_frame(ents, spec, model).each { |row| parts << row }
          when 'panel'
            panel(ents, spec, model).each { |row| parts << row }
          when 'section'
            parts << section_plane(ents, spec)
          when 'volute'
            parts << volute(ents, spec, model)
          when 'arc_band'
            parts << arc_band(ents, spec, model)
          when 'ring_band'
            parts << ring_band(ents, spec, model)
          when 'ring_tube'
            parts << ring_tube(ents, spec, model)
          when 'ring_truss'
            parts << ring_truss(ents, spec, model)
          when 'arc_tube'
            parts << arc_tube(ents, spec, model)
          when 'arc_truss'
            parts << arc_truss(ents, spec, model)
          when 'corner_fillet'
            parts << corner_fillet(ents, spec, model)
          when 'profile'
            name = spec['name'] || 'profile'
            g = profile_extrude(ents, spec, model, name)
            parts << { 'kind' => 'profile', 'name' => name, 'ok' => true,
                       'size_mm' => bounds_mm(g)['size'] }
          else
            name = spec['name'] || spec['kind'] || 'fixture'
            g = box(ents, spec, name)
            mat = material_for(model, spec)
            g.material = mat if mat
            parts << { 'kind' => spec['kind'] || 'fixture', 'name' => name, 'ok' => true,
                       'size_mm' => bounds_mm(g)['size'] }
          end
        end

        bb = model.bounds
        {
          'units' => 'mm',
          'groups' => model.entities.grep(Sketchup::Group).length,
          'parts' => parts,
          'part_count' => parts.length,
          'bbox_mm' => {
            'min' => [bb.min.x, bb.min.y, bb.min.z].map { |v| (v * 25.4).round(1) },
            'max' => [bb.max.x, bb.max.y, bb.max.z].map { |v| (v * 25.4).round(1) },
            'size' => [(bb.width * 25.4).round(1), (bb.height * 25.4).round(1),
                       (bb.depth * 25.4).round(1)]
          },
          'levels' => data['levels'] || {},
          'questions' => data['questions'] || []
        }
      end
    end
  end
end
