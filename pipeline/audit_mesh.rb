# 精确碰撞快照：把每个顶层组装的面三角化，输出世界坐标三角形。
#
# 由 mesh_collision.py 通过桥执行；只读，不修改模型。
# 输出：$dsh_result = { schema, groups: [{name, triangles: [[p,p,p],...]}], ... }
require 'json'

model = Sketchup.active_model
groups = []
warnings = []
MAX_TRIS = 120_000


def add_face_triangles(face, tr, out)
  loop_ = face.outer_loop
  return unless loop_
  pts = loop_.vertices.map do |v|
    q = tr * v.position
    [q.x.to_f * 25.4, q.y.to_f * 25.4, q.z.to_f * 25.4]
  end
  return if pts.length < 3
  # 扇形三角化；大多数舞台面是凸多边形/四边形
  (1...(pts.length - 1)).each do |i|
    out << [pts[0], pts[i], pts[i + 1]]
    return if out.length >= MAX_TRIS
  end
rescue StandardError => e
  warnings << "面三角化跳过：#{e.message}"
end


def walk(entities, tr, out, depth, warnings)
  return if depth > 8
  entities.each do |e|
    if e.is_a?(Sketchup::Face)
      add_face_triangles(e, tr, out)
    elsif e.is_a?(Sketchup::Group) || e.is_a?(Sketchup::ComponentInstance)
      begin
        walk(e.definition.entities, tr * e.transformation, out, depth + 1, warnings)
      rescue StandardError => ex
        warnings << "子组跳过：#{ex.message}"
      end
    end
    break if out.length >= MAX_TRIS
  end
end

begin
  top = model.entities.to_a
  top.each do |e|
    next unless e.is_a?(Sketchup::Group) || e.is_a?(Sketchup::ComponentInstance)
    name = (e.respond_to?(:name) ? e.name.to_s : '')
    name = "#{e.typename}##{e.entityID}" if name.empty?
    tris = []
    walk(e.definition.entities, e.transformation, tris, 0, warnings)
    next if tris.empty?
    groups << { 'name' => name, 'triangles' => tris }
    break if groups.length >= 300
  end
  $dsh_result = {
    'schema' => 'su.mesh-snapshot.v1',
    'groups' => groups,
    'counts' => {
      'groups' => groups.length,
      'triangles' => groups.sum { |g| g['triangles'].length },
      'max_tris' => MAX_TRIS
    },
    'warnings' => warnings
  }
rescue Exception => e
  $dsh_result = { 'error' => "#{e.class}: #{e.message}", 'backtrace' => (e.backtrace || []).first(8) }
end
