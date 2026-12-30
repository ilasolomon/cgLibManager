def panes():
    """3ds Max writes picture-frame and clock glass into an FBX as solid black, which hides what is behind it: make those see-through.
    Only pure black, untextured materials whose name starts with glass, on objects made of several materials"""
    import re
    for o in bpy.data.objects:
        if o.type!='MESH' or len(o.data.materials)<2: continue
        for m in o.data.materials:
            if not m or not m.node_tree or not re.match(r'(?i)glass(?!.*(black|dark|screen))',m.name): continue
            for b in m.node_tree.nodes:
                if b.type=='BSDF_PRINCIPLED' and not b.inputs['Base Color'].is_linked and not b.inputs['Alpha'].is_linked and max(b.inputs['Base Color'].default_value[:3])==0 and b.inputs['Alpha'].default_value>.99: b.inputs['Alpha'].default_value=.12; b.inputs['Roughness'].default_value=.05

def cutouts():
    """Blender reads an opacity picture in a USD file as glass (1 - picture into Transmission). A picture there is a cut-out, such as a label or a leaf: put it on Alpha"""
    for m in bpy.data.materials:
        if not m.node_tree: continue
        for b in [n for n in m.node_tree.nodes if n.type=='BSDF_PRINCIPLED']:
            t=b.inputs['Transmission Weight']
            if not t.is_linked or b.inputs['Alpha'].is_linked: continue
            x=t.links[0].from_node
            if x.type!='MATH' or x.operation!='SUBTRACT': continue
            q=next((i for i in x.inputs if i.is_linked),None)
            if not q: continue
            m.node_tree.links.new(q.links[0].from_socket,b.inputs['Alpha']); m.node_tree.links.remove(t.links[0]); t.default_value=0
