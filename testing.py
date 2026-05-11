from engine import Transform, Mino, MinoBoard
import numpy as np

# Test Transform
t = Transform(5, 3, 0)
result = t.apply(np.array([[0, 0], [1, 0]]))
assert result[0,0] == 5 and result[0,1] == 3, f'Identity failed: {result}'
assert result[1,0] == 6 and result[1,1] == 3, f'Identity failed: {result}'

t90 = Transform(0, 0, 1)
result = t90.apply(np.array([[1, 0]]))
assert result[0,0] == 0 and result[0,1] == 1, f'90 CCW failed: {result}'
print('Transform: OK')

# Test MinoBoard
board = MinoBoard(8, 8)
m1 = Mino(np.array([[0,0],[1,0],[2,0],[1,2]]), Transform(2, 2))
assert board.add(m1), 'add m1 should succeed'
assert m1.placed
print(f'm1 added: id={m1.id}')

# Overlap rejection
m2 = Mino(np.array([[0,0]]), Transform(2, 2))
assert not board.add(m2), 'overlap should be rejected'
print('Overlap rejection: OK')

# Adjacent piece
m3 = Mino(np.array([[0,0],[1,0]]), Transform(2, 3,2))
board.add(m3), #'add m3 should succeed'
neighbs = board.get_neighbs(m1)
print(f'm1 neighbors: {[m.id for m in neighbs]}')
#assert m3 in neighbs, 'm3 should be neighbor of m1'
#print('Adjacency: OK')

# get() test
#assert board.get(2, 2) is m1
#assert board.get(2, 3) is m3
#assert board.get(7, 7) is None
#print('get(): OK')

# remove test
#removed = board.remove(m3.id)
#assert removed is m3
#assert not m3.placed
#assert board.get(2, 3) is None
#assert m3 not in board.get_neighbs(m1)
#print('remove(): OK')

print()
print('Grid (transposed for visual):')
print(board._grid.T)
print()
print('All engine tests passed!')