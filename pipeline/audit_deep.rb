# 深度审计快照 v2：把顶层组按“面连通分量”切成构件簇，输出世界坐标 bbox。
#
# 由 audit_deep.py 通过桥执行；只读，不修改模型。
# 为什么按面聚类：一个组里可能塞了 8 盏立灯/12 个灯笼/一排柱子，
# 整组 AABB 会把正常接触报成干涉。面连通分量能把它们拆开。
#
# $dsh_result = {
#   schema: "su.audit-deep-snapshot.v2",
#   clusters: [[assembly, cluster_id, face_count, minx,miny,minz, maxx,maxy,maxz], ...],
#   counts: {...}, warnings: [...], model_bbox: {...}
# }
require 'json'

model = Sketchup.active_model
clusters = []
warnings = []
assembly_ids = {}
MAX_FACES = 30000
MAX_DEPTH = 6
MAX_OCCLUSION = 200


def world_bbox(bb, tr)
  xs = []
  ys = []
  zs = []
  8.times do |i|
    q = tr * bb.corner(i)
    xs << q.x.to_f * 25.4
    ys << q.y.to_f * 25.4
    zs << q.z.to_f * 25.4
  end
  [xs.min, ys.min, zs.min, xs.max, ys.max, zs.max].map { |v| v.round(2) }
end


def find(parent, i)
  while parent[i] != i
    parent[i] = parent[parent[i]]
    i = parent[i]
  end
  i
end


def union(parent, a, b)
  ra = find(parent, a)
  rb = find(parent, b)
  parent[rb] = ra if ra != rb
end


def collect_faces(entities, tr, depth, faces, warnings)
  return if depth > MAX_DEPTH
  entities.each do |e|
    if e.is_a?(Sketchup::Face)
      faces << [e, tr]
    elsif e.is_a?(Sketchup::Group) || e.is_a?(Sketchup::ComponentInstance)
      begin
        collect_faces(e.definition.entities, tr * e.transformation,
                      depth + 1, faces, warnings)
      rescue StandardError => ex
        warnings << "跳过 #{e.typename}: #{ex.message}"
      end
    end
  end
end


def cluster_group(assembly, assembly_id, faces, clusters)
  n = faces.length
  parent = (0...n).to_a
  edge_first = {}
  faces.each_with_index do |(face, _tr), i|
    face.edges.each do |edge|
      key = edge.object_id
      if edge_first.key?(key)
        union(parent, edge_first[key], i)
      else
        edge_first[key] = i
      end
    end
  end
  groups = Hash.new { |h, k| h[k] = [] }
  n.times { |i| groups[find(parent, i)] << i }
  groups.values.each_with_index do |idxs, ci|
    bb = Geom::BoundingBox.new
    idxs.each do |i|
      face, _tr = faces[i]
      fb = face.bounds
      bb.add(fb) if fb && fb.valid?
    end
    next unless bb.valid?
    # 同一 assembly 的 face 可能有不同累积变换；按每个 face 的世界 bbox 合并更稳
    min = [Float::INFINITY, Float::INFINITY, Float::INFINITY]
    max = [-Float::INFINITY, -Float::INFINITY, -Float::INFINITY]
    idxs.each do |i|
      face, tr = faces[i]
      fb = face.bounds
      next unless fb && fb.valid?
      v = world_bbox(fb, tr)
      min[0] = [min[0], v[0]].min; min[1] = [min[1], v[1]].min; min[2] = [min[2], v[2]].min
      max[0] = [max[0], v[3]].max; max[1] = [max[1], v[4]].max; max[2] = [max[2], v[5]].max
    end
    next unless min[0] < Float::INFINITY
    clusters << [assembly, ci, idxs.length,
                 min[0].round(2), min[1].round(2), min[2].round(2),
                 max[0].round(2), max[1].round(2), max[2].round(2),
                 assembly_id]
  end
end


def safe_name(e)
  n = (e.respond_to?(:name) ? e.name.to_s : '')
  n.empty? ? "#{e.typename}##{(e.entityID rescue '?')}" : n
end

begin
  top = model.entities.to_a
  top.each do |e|
    next unless e.is_a?(Sketchup::Group) || e.is_a?(Sketchup::ComponentInstance)
    name = (e.respond_to?(:name) ? e.name.to_s : '')
    name = "#{e.typename}##{e.entityID}" if name.empty?
    assembly_ids[e.entityID] = name
    tr = e.transformation
    faces = []
    collect_faces(e.definition.entities, tr, 0, faces, warnings)
    if faces.empty?
      bb = e.definition.bounds
      if bb && bb.valid?
        v = world_bbox(bb, tr)
        clusters << [name, 0, 0, v[0], v[1], v[2], v[3], v[4], v[5], e.entityID]
      end
      next
    end
    if faces.length > MAX_FACES
      warnings << "#{name} 面数 #{faces.length} 超过上限，取前 #{MAX_FACES}"
      faces = faces.first(MAX_FACES)
    end
    cluster_group(name, e.entityID, faces, clusters)
    break if clusters.length > 4000
  end
  mb = world_bbox(model.bounds, Geom::Transformation.new)
  lights = []
  top.each do |e|
    next unless e.is_a?(Sketchup::Group) || e.is_a?(Sketchup::ComponentInstance)
    name = safe_name(e)
    next unless name =~ /灯|LAMP|LIGHT|LampBody/i
    begin
      tr = e.transformation
      axis = tr.zaxis
      next if axis.length == 0
      axis.normalize!
      c = tr * e.bounds.center
      target = Geom::Point3d.new(0, model.bounds.center.y, model.bounds.center.z)
      dir = Geom::Vector3d.new(target.x - c.x, target.y - c.y, target.z - c.z)
      next if dir.length == 0
      dir.normalize!
      angle = axis.angle_between(dir) * 180.0 / Math::PI
      lights << [name, axis.x.round(3), axis.y.round(3), axis.z.round(3),
                 angle.round(1), (c.x * 25.4).round(1), (c.y * 25.4).round(1),
                 (c.z * 25.4).round(1)]
    rescue StandardError => ex
      warnings << "灯轴检查跳过 #{name}: #{ex.message}"
    end
  end
  occlusion = []
  if $audit_occlusion
    begin
      cam = model.active_view.camera
      eye = cam.eye
      checked = 0
      clusters.each do |c|
        next unless c[9]
        cx = (c[3] + c[6]) / 2.0
        cy = (c[4] + c[7]) / 2.0
        cz = (c[5] + c[8]) / 2.0
        target = Geom::Point3d.new(cx / 25.4, cy / 25.4, cz / 25.4)
        hit = model.raytest([eye, target])
        checked += 1
        next unless hit && hit[0]
        point = hit[0]
        path = hit[1] || []
        d_eye = eye.distance(point)
        d_target = eye.distance(target)
        next if d_eye >= d_target - 0.2  # 5mm 容差，命中的是目标自身附近
        top_id = path.map { |x| (x.entityID rescue nil) }.find { |id| assembly_ids.key?(id) }
        next if top_id == c[9]
        occluder = assembly_ids[top_id] || 'unknown'
        occlusion << [c[0], c[1], occluder, ((d_target - d_eye) * 25.4).round(1)]
        break if occlusion.length >= MAX_OCCLUSION
      end
      warnings << "遮挡检查达到上限 #{MAX_OCCLUSION}" if occlusion.length >= MAX_OCCLUSION
    rescue StandardError => ex
      warnings << "遮挡检查失败：#{ex.class}: #{ex.message}"
    end
  end
  $dsh_result = {
    'schema' => 'su.audit-deep-snapshot.v2',
    'clusters' => clusters,
    'occlusion' => occlusion,
    'lights' => lights,
    'counts' => {
      'clusters' => clusters.length,
      'top_level' => top.count { |e| e.is_a?(Sketchup::Group) || e.is_a?(Sketchup::ComponentInstance) },
      'max_faces' => MAX_FACES,
      'occlusion' => occlusion.length,
      'lights' => lights.length
    },
    'warnings' => warnings,
    'model_bbox' => mb
  }
rescue Exception => e
  $dsh_result = { 'error' => "#{e.class}: #{e.message}", 'backtrace' => (e.backtrace || []).first(8) }
end
